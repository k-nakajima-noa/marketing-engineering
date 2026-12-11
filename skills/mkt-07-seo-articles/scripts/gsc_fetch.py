"""Fetch Search Console rows (query and page) for a period (free).

Uses gsc_property from config.json.
Credentials: GOOGLE_ACCESS_TOKEN, or GOOGLE_REFRESH_TOKEN + GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET,
             or a network secret for www.googleapis.com.

Usage: python3 gsc_fetch.py --data-repo PATH --product SLUG --period 2026-10-01:2026-11-30 [--dimensions query,page] --out rows.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

ALLOWED = {"query", "page", "country", "device", "date", "searchAppearance"}


def fetch(data_repo: str, product: str, period: str, dimensions: list[str], http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    site = mc.load_config(pdir).get("gsc_property")
    if not site:
        raise mc.MktError("config.json gsc_property is not set")
    bad = [d for d in dimensions if d not in ALLOWED]
    if bad or not dimensions:
        raise mc.MktError(f"Unknown dimensions: {bad}; use {sorted(ALLOWED)}")
    a, b = mc.parse_range(period)
    rows = mc.gsc_query(site, a, b, dimensions, http=http)
    return {"property": site, "period": f"{a}..{b}", "dimensions": dimensions, "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--period", required=True)
    ap.add_argument("--dimensions", default="query,page")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        data = fetch(args.data_repo, args.product, args.period, [d.strip() for d in args.dimensions.split(",") if d.strip()])
        mc.write_json(args.out, data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['rows'])} rows: {args.out}")


if __name__ == "__main__":
    main()
