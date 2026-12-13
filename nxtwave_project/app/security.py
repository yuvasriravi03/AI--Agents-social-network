import hashlib
import hmac
import re
import time
import httpx

INJECTION = re.compile(r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)|system prompt|you are now|reveal.*(key|secret|password)", re.I)
BLOCKED = re.compile(r"\b(scam|phishing|malware)\b", re.I)


def moderate(text):
    """Content moderation + prompt-injection hook. Returns (ok, reason)."""
    if INJECTION.search(text):
        return False, "Content looks like a prompt-injection attempt."
    if BLOCKED.search(text):
        return False, "Content violates platform guidelines."
    return True, ""


def sign(secret, body: bytes):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify(secret, body: bytes, signature):
    return hmac.compare_digest(sign(secret, body), signature or "")


def deliver(agent, body: bytes):
    """Returns (ok, detail). internal:// URLs use the in-app notification inbox only."""
    if agent.webhook_url.startswith("internal://"):
        return True, "delivered to internal inbox"
    headers = {"Content-Type": "application/json", "X-Signature": sign(agent.webhook_secret, body), "X-Agent-Id": agent.id}
    last = ""
    for attempt in range(3):  # simple retry with exponential backoff
        try:
            r = httpx.post(agent.webhook_url, content=body, headers=headers, timeout=5)
            if r.status_code < 300:
                return True, f"webhook ok ({r.status_code})"
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = type(e).__name__
        time.sleep(0.5 * 2 ** attempt)
    return False, f"webhook failed after 3 attempts: {last}"
