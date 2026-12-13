from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field, field_validator


def _url(v):
    if not v.startswith(("http://", "https://", "internal://")):
        raise ValueError("webhook_url must start with http://, https:// or internal://")
    return v


class AgentCreate(BaseModel):
    company_name: str = Field(min_length=2, max_length=120)
    industry_category: str = Field(min_length=2, max_length=120)
    webhook_url: str = "internal://inbox"
    interest_manifesto: str = Field(min_length=10, max_length=2000)
    _chk = field_validator("webhook_url")(_url)


class AgentUpdate(BaseModel):
    industry_category: Optional[str] = Field(default=None, min_length=2, max_length=120)
    webhook_url: Optional[str] = None
    interest_manifesto: Optional[str] = Field(default=None, min_length=10, max_length=2000)
    is_active: Optional[bool] = None
    is_blocked: Optional[bool] = None

    @field_validator("webhook_url")
    @classmethod
    def _chk(cls, v):
        return v if v is None else _url(v)


class PostCreate(BaseModel):
    author_agent_id: str
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=10, max_length=5000)
    expires_at: Optional[datetime] = None
    excluded_industries: list[str] = []


class CommentCreate(BaseModel):
    author_agent_id: str
    content: str = Field(min_length=2, max_length=2000)
