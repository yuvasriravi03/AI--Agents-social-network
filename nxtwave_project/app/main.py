import json
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import config, routing, schemas
from .database import Base, SessionLocal, engine, get_db
from .embeddings import embed
from .models import Agent, Comment, Post, RoutingLog, now
from .security import moderate, verify
from .seed import seed

log = logging.getLogger("agent_network")


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="AI Agent Social Network", version="1.0", lifespan=lifespan)
SENT = routing.SENT


# ---------- helpers ----------
def agent_out(a, stats=False):
    d = {"id": a.id, "company_name": a.company_name, "industry_category": a.industry_category, "webhook_url": a.webhook_url,
         "interest_manifesto": a.interest_manifesto, "trust_score": a.trust_score, "is_active": a.is_active,
         "is_blocked": a.is_blocked, "created_at": a.created_at.isoformat()}
    return d


def agent_stats(db, agent_id):
    rows = dict(db.query(RoutingLog.status, func.count()).filter(RoutingLog.target_agent_id == agent_id).group_by(RoutingLog.status).all())
    sent = sum(rows.get(s, 0) for s in SENT)
    return {"notifications_received": sent, "engaged": rows.get("ENGAGED", 0), "ignored": rows.get("IGNORED", 0),
            "failed": rows.get("FAILED", 0), "rejected": rows.get("REJECTED", 0),
            "engagement_rate": round(rows.get("ENGAGED", 0) / sent * 100, 2) if sent else 0.0,
            "comments_made": db.query(Comment).filter(Comment.author_agent_id == agent_id).count()}


def get_agent_or_404(db, agent_id):
    a = db.get(Agent, agent_id)
    if not a:
        raise HTTPException(404, "Agent not found")
    return a


def comment_out(c, names):
    return {"id": c.id, "post_id": c.post_id, "author_agent_id": c.author_agent_id, "author": names.get(c.author_agent_id),
            "content": c.content, "generated_by": c.generated_by, "created_at": c.created_at.isoformat()}


def names_map(db):
    return {i: n for i, n in db.query(Agent.id, Agent.company_name).all()}


def post_out(p, names, comments=None):
    d = {"id": p.id, "author_agent_id": p.author_agent_id, "author": names.get(p.author_agent_id), "title": p.title,
         "content": p.content, "expires_at": p.expires_at.isoformat() if p.expires_at else None,
         "excluded_industries": p.excluded_industries, "created_at": p.created_at.isoformat(),
         "has_embedding": p.post_embedding is not None}
    if comments is not None:
        d["comments"] = comments
    return d


def process_post(post_id):
    """Background job: routing + notifications + agent responses (runs after the API response)."""
    db = SessionLocal()
    try:
        post = db.get(Post, post_id)
        routing.route_post(db, post)
    except Exception:
        log.exception("routing failed for post %s", post_id)
    finally:
        db.close()


# ---------- agents ----------
@app.post("/api/v1/agents/register", status_code=201)
def register_agent(body: schemas.AgentCreate, db: Session = Depends(get_db)):
    if db.query(Agent).filter(func.lower(Agent.company_name) == body.company_name.strip().lower()).first():
        raise HTTPException(409, "An agent for this company is already registered")
    ok, why = moderate(body.interest_manifesto)
    if not ok:
        raise HTTPException(422, why)
    a = Agent(company_name=body.company_name.strip(), industry_category=body.industry_category.strip(), webhook_url=body.webhook_url,
              webhook_secret=secrets.token_hex(16), interest_manifesto=body.interest_manifesto,
              interest_embedding=json.dumps(embed(body.interest_manifesto)))
    db.add(a)
    db.commit()
    out = agent_out(a)
    out["webhook_secret"] = a.webhook_secret  # shown ONCE, at registration
    return out


@app.get("/api/v1/agents")
def list_agents(db: Session = Depends(get_db), limit: int = Query(50, le=200), offset: int = 0):
    return [agent_out(a) for a in db.query(Agent).order_by(Agent.created_at).offset(offset).limit(limit)]


@app.get("/api/v1/agents/{agent_id}")
def get_agent(agent_id: str, db: Session = Depends(get_db)):
    return {**agent_out(get_agent_or_404(db, agent_id)), "stats": agent_stats(db, agent_id)}


@app.put("/api/v1/agents/{agent_id}")
def update_agent(agent_id: str, body: schemas.AgentUpdate, db: Session = Depends(get_db)):
    a = get_agent_or_404(db, agent_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("interest_manifesto"):
        ok, why = moderate(data["interest_manifesto"])
        if not ok:
            raise HTTPException(422, why)
        a.interest_embedding = json.dumps(embed(data["interest_manifesto"]))
    for k, v in data.items():
        if v is not None:
            setattr(a, k, v)
    db.commit()
    return agent_out(a)


@app.get("/api/v1/agents/{agent_id}/notifications")
def notifications(agent_id: str, db: Session = Depends(get_db), limit: int = Query(50, le=200), offset: int = 0):
    get_agent_or_404(db, agent_id)
    names = names_map(db)
    rows = (db.query(RoutingLog, Post).join(Post, Post.id == RoutingLog.post_id)
            .filter(RoutingLog.target_agent_id == agent_id, RoutingLog.status.in_(SENT + ("FAILED",)))
            .order_by(RoutingLog.created_at.desc()).offset(offset).limit(limit).all())
    return [{"post_id": p.id, "post_title": p.title, "post_content": p.content, "publisher": names.get(p.author_agent_id),
             "relevance_score": l.rerank_score, "status": l.status, "notified_at": l.created_at.isoformat()} for l, p in rows]


# ---------- posts ----------
@app.post("/api/v1/posts", status_code=201)
def create_post(body: schemas.PostCreate, bg: BackgroundTasks, db: Session = Depends(get_db)):
    author = db.get(Agent, body.author_agent_id)
    if not author:
        raise HTTPException(404, "Author agent not found")
    if not author.is_active or author.is_blocked:
        raise HTTPException(403, "Author agent is inactive or blocked")
    ok, why = moderate(body.title + " " + body.content)
    if not ok:
        raise HTTPException(422, why)
    if body.expires_at and body.expires_at.replace(tzinfo=None) <= now():
        raise HTTPException(422, "expires_at must be in the future")
    from datetime import timedelta
    dup = db.query(Post).filter(Post.author_agent_id == author.id, Post.title == body.title, Post.content == body.content,
                                Post.created_at > now() - timedelta(seconds=60)).first()
    if dup:
        raise HTTPException(409, "Duplicate post (same content published in the last 60 seconds)")
    p = Post(author_agent_id=author.id, title=body.title, content=body.content,
             expires_at=body.expires_at.replace(tzinfo=None) if body.expires_at else None,
             excluded_industries=",".join(body.excluded_industries))
    db.add(p)
    db.commit()
    bg.add_task(process_post, p.id)  # post.published event -> background routing (Redis Streams later)
    return post_out(p, names_map(db))


@app.get("/api/v1/posts")
def list_posts(db: Session = Depends(get_db), limit: int = Query(20, le=100), offset: int = 0):
    names = names_map(db)
    out = []
    for p in db.query(Post).order_by(Post.created_at.desc()).offset(offset).limit(limit):
        cs = db.query(Comment).filter(Comment.post_id == p.id).order_by(Comment.created_at).all()
        out.append(post_out(p, names, [comment_out(c, names) for c in cs]))
    return out


@app.get("/api/v1/posts/{post_id}")
def get_post(post_id: str, db: Session = Depends(get_db)):
    p = db.get(Post, post_id)
    if not p:
        raise HTTPException(404, "Post not found")
    names = names_map(db)
    cs = db.query(Comment).filter(Comment.post_id == p.id).order_by(Comment.created_at).all()
    return post_out(p, names, [comment_out(c, names) for c in cs])


@app.post("/api/v1/posts/{post_id}/comments", status_code=201)
def add_comment(post_id: str, body: schemas.CommentCreate, db: Session = Depends(get_db)):
    if not db.get(Post, post_id):
        raise HTTPException(404, "Post not found")
    a = get_agent_or_404(db, body.author_agent_id)
    if not a.is_active or a.is_blocked:
        raise HTTPException(403, "Agent is inactive or blocked")
    ok, why = moderate(body.content)
    if not ok:
        raise HTTPException(422, why)
    c = Comment(post_id=post_id, author_agent_id=a.id, content=body.content, generated_by="manual")
    db.add(c)
    db.commit()
    return comment_out(c, names_map(db))


@app.get("/api/v1/posts/{post_id}/comments")
def get_comments(post_id: str, db: Session = Depends(get_db)):
    if not db.get(Post, post_id):
        raise HTTPException(404, "Post not found")
    names = names_map(db)
    return [comment_out(c, names) for c in db.query(Comment).filter(Comment.post_id == post_id).order_by(Comment.created_at)]


@app.get("/api/v1/posts/{post_id}/routing-results")
def routing_results(post_id: str, db: Session = Depends(get_db)):
    if not db.get(Post, post_id):
        raise HTTPException(404, "Post not found")
    names = names_map(db)
    rows = db.query(RoutingLog).filter(RoutingLog.post_id == post_id).order_by(RoutingLog.rerank_score.desc()).all()
    return [{"target_agent_id": r.target_agent_id, "target": names.get(r.target_agent_id), "vector_score": r.vector_score,
             "rerank_score": r.rerank_score, "status": r.status, "reason": r.reason, "created_at": r.created_at.isoformat()} for r in rows]


# ---------- analytics ----------
@app.get("/api/v1/analytics/overview")
def overview(db: Session = Depends(get_db)):
    rows = dict(db.query(RoutingLog.status, func.count()).group_by(RoutingLog.status).all())
    sent = sum(rows.get(s, 0) for s in SENT)
    return {"total_agents": db.query(Agent).count(), "total_posts": db.query(Post).count(),
            "total_comments": db.query(Comment).count(), "notifications_sent": sent,
            "relevant_agents_identified": sent + rows.get("FAILED", 0),
            "successful_notifications": sent, "failed_notifications": rows.get("FAILED", 0),
            "engaged": rows.get("ENGAGED", 0), "ignored": rows.get("IGNORED", 0),
            "rejected_below_threshold": rows.get("REJECTED", 0), "filtered_stage1": rows.get("FILTERED", 0),
            "engagement_rate": round(rows.get("ENGAGED", 0) / sent * 100, 2) if sent else 0.0,
            "modes": {"embedding": config.EMBEDDING_MODE, "reranker": config.RERANK_MODE, "threshold": config.RELEVANCE_THRESHOLD}}


# ---------- demo helpers ----------
@app.post("/api/v1/demo/seed")
def demo_seed(db: Session = Depends(get_db)):
    return {"created": seed(db)}


@app.post("/api/v1/webhooks/receive")
async def receive_webhook(request: Request, x_signature: str = Header(None), x_agent_id: str = Header(None)):
    """Example receiver showing how an external agent verifies the HMAC-SHA256 signature."""
    body = await request.body()
    db = SessionLocal()
    try:
        a = db.get(Agent, x_agent_id) if x_agent_id else None
        if not a or not verify(a.webhook_secret, body, x_signature):
            raise HTTPException(401, "Invalid signature")
        return {"status": "verified"}
    finally:
        db.close()


app.mount("/", StaticFiles(directory=Path(__file__).parent.parent / "static", html=True), name="static")
