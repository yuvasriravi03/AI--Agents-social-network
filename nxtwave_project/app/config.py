import os
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./agent_network.db")
# Notification threshold. The brief recommends 0.75 for a real cross-encoder / LLM judge.
# The local fallback reranker is a heuristic with a different score scale, so default is 0.45.
RELEVANCE_THRESHOLD = float(os.getenv("RELEVANCE_THRESHOLD", "0.45"))
TOP_K = int(os.getenv("TOP_K", "50"))
EMBEDDING_MODE = "local-concept-fallback"   # NOT a real neural embedding
RERANK_MODE = "heuristic-fallback"          # NOT an LLM / cross-encoder
