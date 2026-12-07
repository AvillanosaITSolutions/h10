"""Our own stand-ins for the numbers Helium 10 estimates itself.

Walmart does not publish sales or listing scores. The coefficients in model.json
are fitted by calibrate.py against real Helium 10 exports in base/, so the
estimates land in the same range as H10's, but they will not match exactly.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

MODEL_PATH = Path(__file__).with_name("model.json")


def load_model(path: Path = MODEL_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sales_features(reviews: float, position: int, rating: float | None, price: float,
                   next_day: bool, sponsored: bool) -> list[float]:
    """Feature vector shared by calibrate.py and estimate_sales()."""
    return [
        1.0,
        math.log1p(reviews or 0),
        math.log1p(position),
        rating or 0.0,
        math.log(price) if price and price > 0 else 0.0,
        1.0 if next_day else 0.0,
        1.0 if sponsored else 0.0,
    ]


def estimate_sales(model: dict, **features) -> int:
    """Monthly units sold on Walmart."""
    coef = model["sales_coef"]
    x = sales_features(**features)
    log_sales = sum(c * v for c, v in zip(coef, x))
    return max(0, round(math.exp(log_sales) * model.get("sales_smear", 1.0) - 1))


def rating_score(rating: float | None) -> int:
    # Exact match with every H10 row in base/: rating x 20, 0 when unrated.
    return round(rating * 20) if rating else 0


def content_score(title: str, images: int, description_words: int, has_features: bool) -> int:
    """Listing-content quality: title length, image count, description, key features."""
    score = 100
    n = len(title)
    if n < 50:
        score -= 3
    elif n > 150:
        score -= min(4, 1 + (n - 150) // 25)
    if images < 4:
        score -= 4 - images
    if description_words < 50:
        score -= 2
    if not has_features:
        score -= 1
    return max(0, score)


def offer_score(price: float | None, in_stock: bool, sellers: int) -> int:
    if not price:
        return 0
    if not in_stock:
        return 50
    return 100


def listing_score(model: dict, content: int, offer: int, rating: int) -> int:
    w = model["listing_weights"]  # [content, offer, rating, intercept]
    return round(w[0] * content + w[1] * offer + w[2] * rating + w[3])
