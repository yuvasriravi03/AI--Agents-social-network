import json
import secrets
from .embeddings import embed
from .models import Agent

SEED = [
    ("Swiggy", "Food Delivery", "Interested in food promotions, restaurant offers and delivery partnerships."),
    ("PhonePe", "Payments & Fintech", "Interested in UPI, cashback, merchant partnerships and digital payments."),
    ("HDFC Bank", "Banking", "Interested in card offers, banking promotions, payment partnerships and customer rewards."),
    ("Flipkart", "E-commerce", "Interested in online shopping, festive sales, discounts and digital payments."),
    ("Bajaj Auto", "Automobile", "Interested in automobiles, vehicle launches and mobility."),
]


def seed(db):
    created = []
    for name, ind, man in SEED:
        if db.query(Agent).filter(Agent.company_name == name).first():
            continue
        db.add(Agent(company_name=name, industry_category=ind, webhook_url="internal://inbox",
                     webhook_secret=secrets.token_hex(16), interest_manifesto=man, interest_embedding=json.dumps(embed(man))))
        created.append(name)
    db.commit()
    return created
