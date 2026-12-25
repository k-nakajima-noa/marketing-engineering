"""Fetch Search Console rows (query and page) for a period (free).

Uses gsc_property from config.json.
Credentials: GOOGLE_ACCESS_TOKEN, or GOOGLE_REFRESH_TOKEN + GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET,
             or a network secret for www.googleapis.com.

Default period: the 90 days that end on the latest day Search Console has final data for (read
from Search Console itself, because the delay varies).
When the dimensions include page and query, the same period is also fetched by query alone
("query_rows"): grouped by page, a search that shows two of your pages counts two impressions,
so totals per query come from the query-only rows (Search Console Help, "Performance report":
aggregation by property and by page).

Output: data/mkt-07-seo-articles/<date>/gsc.json (keyword_plan.py reads it with --gsc latest).

Usage: python3 gsc_fetch.py --data-repo PATH --product SLUG [--period 2026-10-01:2026-11-30] [--dimensions query,page]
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

SKILL = "mkt-07-seo-articles"
PERIOD_DAYS = 90  # long enough to collect impressions for long-tail queries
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
    out = {"property": site, "period": f"{a}..{b}", "dimensions": dimensions, "rows": rows}
    if "query" in dimensions and "page" in dimensions:
        out["query_rows"] = mc.gsc_query(site, a, b, ["query"], http=http)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--period", help="YYYY-MM-DD:YYYY-MM-DD (default: the last 90 days with data)")
    ap.add_argument("--dimensions", default="query,page")
    args = ap.parse_args()
    try:
        period = args.period
        if not period:
            site = mc.load_config(mc.require_product(args.data_repo, args.product)).get("gsc_property")
            if not site:
                raise mc.MktError("config.json gsc_property is not set")
            period = mc.range_ending(mc.gsc_last_data_date(site), PERIOD_DAYS)
        data = fetch(args.data_repo, args.product, period, [d.strip() for d in args.dimensions.split(",") if d.strip()])
        path = mc.save_run(mc.product_dir(args.data_repo, args.product), SKILL, "gsc", data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['rows'])} rows for {data['period']}: {path}")


if __name__ == "__main__":
    main()
