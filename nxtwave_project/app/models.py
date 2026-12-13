import uuid
from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, String, Text, Index
from .database import Base


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id():
    return str(uuid.uuid4())


class Agent(Base):
    __tablename__ = "agents"
    id = Column(String(36), primary_key=True, default=new_id)
    company_name = Column(String(120), nullable=False, unique=True)
    industry_category = Column(String(120), nullable=False, index=True)
    webhook_url = Column(String(500), nullable=False)
    webhook_secret = Column(String(100), nullable=False)
    interest_manifesto = Column(Text, nullable=False)
    interest_embedding = Column(Text)  # JSON list (SQLite). pgvector Vector column in production.
    trust_score = Column(Float, default=0.5)
    is_active = Column(Boolean, default=True, index=True)
    is_blocked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=now)


class Post(Base):
    __tablename__ = "posts"
    id = Column(String(36), primary_key=True, default=new_id)
    author_agent_id = Column(String(36), ForeignKey("agents.id"), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    post_embedding = Column(Text)
    excluded_industries = Column(Text, default="")
    expires_at = Column(DateTime)
    created_at = Column(DateTime, default=now, index=True)


class Comment(Base):
    __tablename__ = "comments"
    id = Column(String(36), primary_key=True, default=new_id)
    post_id = Column(String(36), ForeignKey("posts.id"), nullable=False, index=True)
    author_agent_id = Column(String(36), ForeignKey("agents.id"), nullable=False)
    content = Column(Text, nullable=False)
    generated_by = Column(String(50), default="manual")
    created_at = Column(DateTime, default=now)


class RoutingLog(Base):
    __tablename__ = "routing_logs"
    id = Column(String(36), primary_key=True, default=new_id)
    post_id = Column(String(36), ForeignKey("posts.id"), nullable=False, index=True)
    target_agent_id = Column(String(36), ForeignKey("agents.id"), nullable=False, index=True)
    vector_score = Column(Float)
    rerank_score = Column(Float)
    # NOTIFIED, ENGAGED, IGNORED, FAILED (+ REJECTED / FILTERED for agents that were not notified)
    status = Column(String(20), nullable=False, index=True)
    reason = Column(Text)
    created_at = Column(DateTime, default=now)

Index("ix_logs_agent_status", RoutingLog.target_agent_id, RoutingLog.status)
