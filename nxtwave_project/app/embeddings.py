"""LOCAL FALLBACK embedding. It is a small hand-made concept lexicon, NOT a neural model.
It gives 'related but not identical words' matching (e.g. discount ~ cashback) for demos.
Swap embed() for OpenAI / Sentence-Transformers later; the rest of the app stays the same."""
import math
import re

DIMS = ["consumer_offers", "payments_finance", "retail_food", "automotive", "festive"]
_L = {
    (1, .4, 0, 0, 0): "discount discounts offer offers promotion promotions promo cashback deal deals sale sales off rewards reward coupon",
    (.4, 1, .2, 0, 0): "upi payment payments pay card cards banking bank wallet merchant merchants fintech loan credit",
    (.3, 0, 1, 0, 0): "food delivery restaurant restaurants dining grocery cuisine",
    (.6, .1, .6, 0, 0): "shopping ecommerce online retail orders order customers customer",
    (0, 0, 0, 1, 0): "automobile automobiles auto vehicle vehicles bike bikes car cars mobility motorcycle scooter launch launches",
    (.4, 0, 0, 0, 1): "diwali festive festival festivals holiday season",
}
LEX = {w: v for v, words in _L.items() for w in words.split()}
STOP = set("a an the of on in for and or to is are we our with all above during at by it this that".split())


def tokens(text):
    t = text.lower().replace("e-commerce", "ecommerce")
    return [w for w in re.findall(r"[a-z0-9]+", t) if w not in STOP]


def embed(text):
    vec = [0.0] * len(DIMS)
    for w in tokens(text):
        weights = LEX.get(w) or LEX.get(w.rstrip("s"))
        if weights:
            for i, x in enumerate(weights):
                vec[i] += x
    return vec


def cosine(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)
