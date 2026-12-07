"""Fetch and parse Walmart search and product pages.

Walmart pages embed their data as JSON in a <script id="__NEXT_DATA__"> tag, so
we read that instead of the rendered HTML. If Walmart answers with its bot check
("Robot or human?") we stop and report it; we never try to solve or get around it.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus

import requests

log = logging.getLogger(__name__)

BASE = "https://www.walmart.com"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


class BlockedError(RuntimeError):
    """Walmart served its bot check instead of the page."""


class Client:
    def __init__(self, delay: tuple[float, float] = (1.5, 3.5), retries: int = 3):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.delay = delay
        self.retries = retries
        self._last = 0.0

    def _wait(self) -> None:
        pause = random.uniform(*self.delay) - (time.monotonic() - self._last)
        if pause > 0:
            time.sleep(pause)
        self._last = time.monotonic()

    def next_data(self, url: str) -> dict:
        """Return the page's __NEXT_DATA__ JSON, retrying with backoff."""
        last_err: Exception | None = None
        for attempt in range(1, self.retries + 1):
            self._wait()
            try:
                resp = self.session.get(url, timeout=30)
                if "Robot or human" in resp.text or "/blocked" in resp.url:
                    raise BlockedError(f"Walmart bot check on {url}")
                resp.raise_for_status()
                m = NEXT_DATA_RE.search(resp.text)
                if not m:
                    raise ValueError(f"no __NEXT_DATA__ in {url}")
                return json.loads(m.group(1))
            except (requests.RequestException, ValueError, BlockedError) as e:
                last_err = e
                log.warning("attempt %d/%d failed for %s: %s", attempt, self.retries, url, e)
                time.sleep(5 * attempt)
        raise last_err  # type: ignore[misc]


# ---------------------------------------------------------------- search page

def _is_result_stack(stack: dict) -> bool:
    title = (stack.get("title") or "").lower()
    return not title or title.startswith("results")


def search(client: Client, query: str, limit: int, max_pages: int = 5) -> list[dict]:
    """Return up to `limit` product tiles from the search results, in page order."""
    items: list[dict] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        url = f"{BASE}/search?q={quote_plus(query)}" + (f"&page={page}" if page > 1 else "")
        data = client.next_data(url)
        result = data["props"]["pageProps"]["initialData"]["searchResult"]
        for stack in result.get("itemStacks") or []:
            if not _is_result_stack(stack):
                continue
            for it in stack.get("items") or []:
                if it.get("__typename") != "Product" or not it.get("usItemId"):
                    continue
                if it["usItemId"] in seen:
                    continue
                seen.add(it["usItemId"])
                items.append(it)
                if len(items) >= limit:
                    return items
        max_page = (result.get("paginationV2") or {}).get("maxPage") or 1
        if not (result.get("hasMorePages") or max_page > page):
            break
    return items


def _badge_text(obj) -> str:
    """All text, icon names and ids inside a badges structure, for keyword checks."""
    return json.dumps(obj or {}).lower()


def parse_tile(it: dict, position: int) -> dict:
    cat_path = ((it.get("category") or {}).get("categoryPath") or "")
    image = (it.get("imageInfo") or {}).get("thumbnailUrl") or it.get("image") or ""
    badges = _badge_text(it.get("badges"))
    return {
        "position": position,
        "id": it["usItemId"],
        "name": it.get("name") or "",
        "image": image.split("?")[0],
        "category": cat_path.split("/")[-1] if cat_path else (it.get("catalogProductType") or ""),
        "price": it.get("price") or None,
        "rating": it.get("averageRating"),
        "reviews": it.get("numberOfReviews") or 0,
        "sponsored": bool(it.get("isSponsoredFlag")),
        "wplus": "wplus" in badges or "walmart plus" in badges,
        "seller_name": it.get("sellerName") or "",
        "in_stock": (it.get("availabilityStatus") or "IN_STOCK") == "IN_STOCK",
        "tile_badges": badges,
    }


# --------------------------------------------------------------- product page

def _first(*vals):
    for v in vals:
        if v not in (None, "", [], {}):
            return v
    return None


def product(client: Client, item_id: str) -> dict:
    data = client.next_data(f"{BASE}/ip/{item_id}")
    d = data["props"]["pageProps"]["initialData"]["data"]
    p = d.get("product") or {}
    idml = d.get("idml") or {}

    options = p.get("fulfillmentOptions") or []
    ship = next((o for o in options if o.get("type") == "SHIPPING"), {}) or {}
    speed = ship.get("speedDetails") or {}
    badge = (speed.get("fulfillmentBadge") or "").lower()
    days = None
    if speed.get("deliveryDate"):
        try:
            due = datetime.fromisoformat(speed["deliveryDate"].replace("Z", "+00:00"))
            days = (due.date() - datetime.now(timezone.utc).date()).days
        except ValueError:
            pass
    next_day = badge in ("today", "tomorrow") or (days is not None and days <= 1)
    two_day = not next_day and (badge in ("2-day", "2 day") or (days is not None and days == 2))

    pickup = next((o for o in options if o.get("type") == "PICKUP"), {}) or {}
    price = ((p.get("priceInfo") or {}).get("currentPrice") or {}).get("price")
    features = _first(idml.get("productHighlights"), idml.get("keyFeatures"),
                      (idml.get("genAiDetails") or {}).get("genAiDescriptionBullet")) or ""
    description = _first(idml.get("longDescription"), p.get("shortDescription")) or ""

    return {
        "brand": p.get("brand") or "",
        "upc": p.get("upc") or "",
        "price": price,
        "rating": p.get("averageRating"),
        "reviews": p.get("numberOfReviews"),
        "images": len((p.get("imageInfo") or {}).get("allImages") or []),
        "sellers": p.get("transactableOfferCount") or 1,
        "seller_type": "1P" if (p.get("sellerType") or "").upper() == "INTERNAL" else "3P",
        "pro_seller": bool(p.get("hasSellerBadge")),
        "wfs": bool(p.get("wfsEnabled")),
        "pickup": (pickup.get("availabilityStatus") or "") == "IN_STOCK",
        "next_day": next_day,
        "two_day": two_day,
        "in_stock": (p.get("availabilityStatus") or "IN_STOCK") == "IN_STOCK",
        "description_len": len(re.sub(r"<[^>]+>", " ", str(description)).split()),
        "has_features": bool(features),
        "specs": len(idml.get("specifications") or []),
        "page_badges": _badge_text(p.get("badges")),
    }
