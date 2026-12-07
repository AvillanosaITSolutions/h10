"""Scrape Walmart search results and write Helium 10 Xray-format CSVs.

    python -m xray                      # every keyword in config.json
    python -m xray --only SS            # one keyword code
    python -m xray --out output --date 2026-12-07
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
from datetime import date
from pathlib import Path

from . import estimate, walmart

log = logging.getLogger("xray")

COLUMNS = [
    "Product Details", "URL", "Image URL", "Brand", "Category", "Product ID", "UPC Code",
    "Price ", "Ratings", "Review Count", "Images", "Active Sellers #", "Walmart Sales",
    "Walmart Revenue", "ASIN", "AMZ Price", "AMZ Sales", "AMZ Revenue", "AMZ BSR",
    "Active AMZ Sellers", "NextDay Eligible", "2-Day Delivery", "Seller type",
    "Listing Score", "Content Score", "Offer Score", "Rating Score",
]
NA = "N/A"
# Keyword codes end up in file names; the download page enforces the same rule.
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,20}$")


def fmt_num(v: float | None) -> str:
    """24.99 -> '24.99', 28.0 -> '28', 37.70 -> '37.7' (as in H10 exports)."""
    if v is None:
        return NA
    return f"{v:.2f}".rstrip("0").rstrip(".")


def yes_no(b: bool) -> str:
    return "Yes" if b else "No"


def build_row(tile: dict, page: dict, model: dict) -> dict:
    price = page["price"] or tile["price"]
    rating = page["rating"] if page["rating"] is not None else tile["rating"]
    reviews = page["reviews"] if page["reviews"] is not None else tile["reviews"]
    if not reviews:
        rating = None

    tags = []
    if tile["wplus"]:
        tags.append("(W+)")
    if page["pro_seller"]:
        tags.append("(PS)")
    if tile["sponsored"]:
        tags.append("(SP)")
    if page["wfs"]:  # best match for H10's "(P)" tag: Walmart Fulfillment Services
        tags.append("(P)")
    details = " ".join(tags + [tile["name"]])

    sales = estimate.estimate_sales(
        model, reviews=reviews, position=tile["position"], rating=rating,
        price=price or 0, next_day=page["next_day"], sponsored=tile["sponsored"],
    ) if price else 0
    revenue = sales * (price or 0)

    r_score = estimate.rating_score(rating)
    c_score = estimate.content_score(tile["name"], page["images"], page["description_len"], page["has_features"])
    o_score = estimate.offer_score(price, page["in_stock"], page["sellers"])

    return {
        "Product Details": details,
        "URL": f"{walmart.BASE}/ip/{tile['id']}?selected=true",
        "Image URL": tile["image"],
        "Brand": page["brand"] or NA,
        "Category": tile["category"] or NA,
        "Product ID": tile["id"],
        "UPC Code": page["upc"] or NA,
        "Price ": fmt_num(price),
        "Ratings": fmt_num(rating),
        "Review Count": str(reviews or 0),
        "Images": str(page["images"]),
        "Active Sellers #": str(page["sellers"]),
        "Walmart Sales": f"{sales:,}",
        "Walmart Revenue": f"{revenue:,.2f}" if revenue else "0",
        # Amazon columns need Amazon data matched by UPC; not collected.
        "ASIN": NA, "AMZ Price": NA, "AMZ Sales": NA, "AMZ Revenue": NA,
        "AMZ BSR": NA, "Active AMZ Sellers": NA,
        "NextDay Eligible": yes_no(page["next_day"]),
        "2-Day Delivery": yes_no(page["two_day"]),
        "Seller type": page["seller_type"],
        "Listing Score": str(estimate.listing_score(model, c_score, o_score, r_score)),
        "Content Score": str(c_score),
        "Offer Score": str(o_score),
        "Rating Score": str(r_score),
    }


def run_keyword(client: walmart.Client, model: dict, query: str, limit: int) -> list[dict]:
    tiles = walmart.search(client, query, limit)
    log.info("%r: %d results", query, len(tiles))
    rows = []
    for pos, raw in enumerate(tiles):
        tile = walmart.parse_tile(raw, pos)
        try:
            page = walmart.product(client, tile["id"])
        except walmart.BlockedError:
            raise
        except Exception as e:  # one bad product page shouldn't sink the file
            log.warning("skipping %s (%s): %s", tile["id"], tile["name"][:40], e)
            continue
        rows.append(build_row(tile, page, model))
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig + LF line endings, matching the H10 export files.
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="xray", description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--out", help="output folder (default: config 'output_dir')")
    ap.add_argument("--date", default=date.today().isoformat(), help="date in the file name")
    ap.add_argument("--only", nargs="*", help="keyword codes to run, e.g. SS CS")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    out_dir = Path(args.out or cfg.get("output_dir", "output"))
    model = estimate.load_model()
    client = walmart.Client(delay=tuple(cfg.get("delay_seconds", [1.5, 3.5])))

    codes = [kw["code"] for kw in cfg["keywords"]]
    bad = [c for c in codes if not CODE_RE.match(c)]
    unknown = [c for c in (args.only or []) if c not in codes]
    if bad or unknown:
        log.error("bad keyword codes in config: %s; not in config: %s", bad, unknown)
        return 2

    failed = []
    for kw in cfg["keywords"]:
        if args.only and kw["code"] not in args.only:
            continue
        try:
            rows = run_keyword(client, model, kw["query"], cfg.get("max_results", 50))
        except Exception as e:
            log.error("%s (%r) failed: %s", kw["code"], kw["query"], e)
            failed.append(kw["code"])
            continue
        if not rows:
            log.error("%s (%r): no rows", kw["code"], kw["query"])
            failed.append(kw["code"])
            continue
        path = out_dir / f"Helium_10_Xray_{args.date} {kw['code']}.csv"
        write_csv(path, rows)
        log.info("wrote %s (%d rows)", path, len(rows))

    if failed:
        log.error("failed keywords: %s", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
