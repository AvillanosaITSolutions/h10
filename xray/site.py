"""Build the static download site from output/*.csv.

    python -m xray.site            # -> site/ (index.html, manifest.json, files/, zips/)

site/ is what GitHub Pages serves. It's rebuilt from scratch each time.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

NAME_RE = re.compile(r"^Helium_10_Xray_(\d{4}-\d{2}-\d{2}) (.+)\.csv$")


def count_rows(path: Path) -> int:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return max(0, sum(1 for _ in csv.reader(fh)) - 1)


def repo_name() -> str:
    """owner/name from GitHub Actions, else from the local git remote."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    try:
        url = subprocess.run(["git", "remote", "get-url", "origin"], capture_output=True,
                             text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


def build(output_dir: Path, site_dir: Path, web_dir: Path, config_path: Path) -> dict:
    keywords = []
    if config_path.exists():
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
        keywords = [{"code": k["code"], "query": k["query"]} for k in cfg.get("keywords", [])]
    labels = {k["code"]: k["query"] for k in keywords}

    if site_dir.exists():
        shutil.rmtree(site_dir)
    (site_dir / "files").mkdir(parents=True)
    (site_dir / "zips").mkdir()
    shutil.copy(web_dir / "index.html", site_dir / "index.html")

    by_date: dict[str, list[dict]] = defaultdict(list)
    for path in sorted(output_dir.glob("*.csv")):
        m = NAME_RE.match(path.name)
        if not m:
            continue
        day, code = m.groups()
        shutil.copy(path, site_dir / "files" / path.name)
        by_date[day].append({
            "code": code,
            "label": labels.get(code, code),
            "name": path.name,
            "url": f"files/{path.name}",
            "rows": count_rows(path),
            "bytes": path.stat().st_size,
        })

    days = []
    for day in sorted(by_date, reverse=True):
        files = sorted(by_date[day], key=lambda f: f["code"])
        zip_name = f"Helium_10_Xray_{day}.zip"
        with zipfile.ZipFile(site_dir / "zips" / zip_name, "w", zipfile.ZIP_DEFLATED) as z:
            for f in files:
                z.write(site_dir / f["url"], f["name"])
        days.append({"date": day, "zip": f"zips/{zip_name}", "files": files})

    manifest = {
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "repo": repo_name(),  # "owner/name", used by the page's keyword editor
        "keywords": keywords,
        "days": days,
    }
    (site_dir / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (site_dir / ".nojekyll").touch()
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--output", default="output")
    ap.add_argument("--site", default="site")
    ap.add_argument("--web", default="web")
    ap.add_argument("--config", default="config.json")
    a = ap.parse_args()
    m = build(Path(a.output), Path(a.site), Path(a.web), Path(a.config))
    n = sum(len(d["files"]) for d in m["days"])
    print(f"built {a.site}/ with {len(m['days'])} day(s), {n} file(s)")


if __name__ == "__main__":
    main()
