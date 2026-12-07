"""Fit model.json from real Helium 10 Xray exports.

    python -m xray.calibrate base/*.csv

Re-run whenever you drop fresher H10 exports into base/ to keep the sales
estimates close to Helium 10's.
"""

from __future__ import annotations

import csv
import glob
import json
import math
import sys

import numpy as np

from .estimate import MODEL_PATH, sales_features


def num(s: str) -> float | None:
    try:
        return float(s.replace(",", "").replace("$", ""))
    except (ValueError, AttributeError):
        return None


def main(paths: list[str]) -> None:
    files = [f for p in paths for f in glob.glob(p)] or glob.glob("base/*.csv")
    X, y, L, Ly = [], [], [], []
    for f in files:
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for pos, r in enumerate(csv.DictReader(fh)):
                price = num(r["Price "])
                if price is None:
                    continue
                X.append(sales_features(
                    reviews=num(r["Review Count"]) or 0,
                    position=pos,
                    rating=num(r["Ratings"]),
                    price=price,
                    next_day=r["NextDay Eligible"] == "Yes",
                    sponsored="(SP)" in r["Product Details"][:30],
                ))
                y.append(math.log1p(num(r["Walmart Sales"]) or 0))
                scores = [num(r[k]) for k in ("Content Score", "Offer Score", "Rating Score", "Listing Score")]
                if None not in scores:
                    L.append(scores[:3] + [1.0])
                    Ly.append(scores[3])

    X, y = np.array(X), np.array(y)
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ coef
    r2 = 1 - (resid ** 2).sum() / ((y - y.mean()) ** 2).sum()
    # Duan smearing: converting a log-scale prediction back with exp() gives the
    # median, not the mean, so totals come out too low. This factor corrects it.
    smear = float(np.exp(resid).mean())
    w, *_ = np.linalg.lstsq(np.array(L), np.array(Ly), rcond=None)

    model = {
        "trained_on": sorted(f.replace("\\", "/") for f in files),
        "rows": len(y),
        "sales_r2": round(float(r2), 3),
        "sales_coef": [round(float(c), 5) for c in coef],
        "sales_smear": round(smear, 5),
        "listing_weights": [round(float(c), 5) for c in w],
    }
    MODEL_PATH.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {MODEL_PATH} from {len(y)} rows, sales R^2 = {r2:.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
