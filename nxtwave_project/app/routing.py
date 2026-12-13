import json
from . import config, agent_brain
from .embeddings import cosine, embed, tokens
from .models import Agent, Comment, RoutingLog
from .security import deliver

SENT = ("NOTIFIED", "ENGAGED", "IGNORED")


def feedback_adjustment(db, agent_id):
    """Explainable feedback: after >=3 outcomes, adjust score by (engage_rate - 0.5) * 0.2 (max +-0.1)."""
    logs = db.query(RoutingLog.status).filter(RoutingLog.target_agent_id == agent_id, RoutingLog.status.in_(("ENGAGED", "IGNORED"))).all()
    if len(logs) < 3:
        return 0.0
    rate = sum(1 for (s,) in logs if s == "ENGAGED") / len(logs)
    return round((rate - 0.5) * 0.2, 4)


def rerank(post_text, agent, vector_score, adj):
    """HEURISTIC fallback reranker (not an LLM): 85% vector score + 15% shared-keyword overlap + feedback."""
    a, b = set(tokens(post_text)), set(tokens(agent.interest_manifesto))
    overlap = min(1.0, len(a & b) / max(1, len(b)) * 3)
    return max(0.0, min(1.0, 0.85 * vector_score + 0.15 * overlap + adj))


def route_post(db, post):
    text = f"{post.title}. {post.content}"
    pvec = embed(text)
    post.post_embedding = json.dumps(pvec)
    author = db.get(Agent, post.author_agent_id)
    excluded = {x.strip().lower() for x in (post.excluded_industries or "").split(",") if x.strip()}

    def log(agent, status, reason, vs=None, rs=None):
        row = RoutingLog(post_id=post.id, target_agent_id=agent.id, vector_score=vs, rerank_score=rs, status=status, reason=reason)
        db.add(row)
        return row

    # Stage 1: metadata filter (author is skipped silently - never a routing target)
    eligible = []
    for a in db.query(Agent).filter(Agent.id != post.author_agent_id).all():
        why = "inactive agent" if not a.is_active else "blocked agent" if a.is_blocked else \
            "excluded industry" if any(e in a.industry_category.lower() for e in excluded) else None
        if why:
            log(a, "FILTERED", f"Stage 1: {why}")
        else:
            eligible.append(a)

    # Stage 2: vector similarity, top-K
    scored = sorted(((cosine(pvec, json.loads(a.interest_embedding or "[]") or [0] * len(pvec)), a) for a in eligible), key=lambda x: -x[0])
    for vs, a in scored[: config.TOP_K]:
        # Stage 3: rerank + threshold
        adj = feedback_adjustment(db, a.id)
        rs = rerank(text, a, vs, adj)
        base = f"vector={vs:.2f}, rerank={rs:.2f} ({config.RERANK_MODE}), feedback_adj={adj:+.2f}, threshold={config.RELEVANCE_THRESHOLD}"
        if rs < config.RELEVANCE_THRESHOLD:
            log(a, "REJECTED", "Below threshold: " + base, vs, rs)
            continue
        payload = json.dumps({"post_id": post.id, "title": post.title, "content": post.content,
                              "publisher": author.company_name, "relevance_score": round(rs, 4),
                              "timestamp": post.created_at.isoformat()}).encode()
        ok, detail = deliver(a, payload)
        row = log(a, "NOTIFIED" if ok else "FAILED", f"{detail}. {base}", vs, rs)
        if ok:
            text_out = agent_brain.decide_and_comment(a, post, rs)
            if text_out:
                db.add(Comment(post_id=post.id, author_agent_id=a.id, content=text_out, generated_by="template-fallback"))
                row.status = "ENGAGED"
            else:
                row.status = "IGNORED"
    db.commit()
