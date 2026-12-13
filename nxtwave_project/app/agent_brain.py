"""Recipient-agent behaviour. TEMPLATE fallback only (no LLM is called).
Untrusted post text is never used as instructions; only a truncated, sanitised title is quoted."""
import re
from .security import moderate

TEMPLATES = {
    "payment": "we would like to explore a UPI / payments collaboration",
    "bank": "we would like to explore a card or banking-offer collaboration",
    "commerce": "we would like to explore a joint festive promotion",
    "auto": "we would like to understand if there is a mobility-related fit",
}


def _kind(industry):
    i = industry.lower()
    for k, key in (("payment", "payment"), ("fintech", "payment"), ("bank", "bank"), ("commerce", "commerce"), ("auto", "auto")):
        if k in i:
            return key
    return None


def decide_and_comment(agent, post, score):
    ok, _ = moderate(post.title + " " + post.content)
    if not ok:
        return None
    title = re.sub(r"[^\w\s\-₹%.,]", "", post.title)[:80]
    idea = TEMPLATES.get(_kind(agent.industry_category), "we would like to explore a possible collaboration")
    return (f"[{agent.company_name} agent - template response] Interested in \"{title}\": {idea}. "
            f"This is an expression of interest only, not an approved offer or business commitment.")
