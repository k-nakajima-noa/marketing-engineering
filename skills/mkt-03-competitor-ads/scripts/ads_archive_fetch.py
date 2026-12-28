"""Fetch competitor ads from the Meta Ad Library API (ads_archive) into the ad_patterns.py format (free).

Limitation (from the official reference): ads that did not reach any location in the EU are
returned only if they are about social issues, elections or politics. Commercial ads shown
only outside the EU cannot be fetched here; read the Ad Library website instead (see SKILL.md).

Needs: an access token of a Meta account that completed identity confirmation
       (META_ACCESS_TOKEN, or a network secret), and graph.facebook.com allowed.

Output: data/mkt-03-competitor-ads/<date>/ads_api.json. Running it again on the same day (for
another competitor) adds to that day's file; the same ad is kept once. ad_patterns.py reads the
latest file by default.

Usage:
  python3 ads_archive_fetch.py --data-repo PATH --product SLUG --api-version v25.0 --countries DE,FR \
      (--page-ids 123,456 | --search-terms "keywords") [--active-status ALL] [--limit 200]
Check the current Graph API version in the official documentation and pass it as --api-version.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-03-competitor-ads"
FIELDS ="id,page_name,ad_creative_bodies,ad_delivery_start_time,ad_delivery_stop_time,publisher_platforms"


def list_param(values: list[str]) -> str:
    """Same array format as the official example (ad_reached_countries=['US'])."""
    for v in values:
        if not re.fullmatch(r"[A-Za-z0-9]+", v):
            raise mc.MktError(f"Invalid value: {v}")
    return "[" + ",".join(f"'{v}'" for v in values) + "]"


def to_rows(items: list[dict]) -> list[dict]:
    """Ads with an ID, an advertiser and text. The link saved is the public Ad Library page of the
    ad (facebook.com/ads/library/?id=<id>), not ad_snapshot_url, which carries the access token."""
    rows = []
    for it in items:
        text = "\n".join(b for b in (it.get("ad_creative_bodies") or []) if b)
        ad_id = str(it.get("id") or "")
        if not ad_id.isdigit() or not it.get("page_name") or not text:
            continue
        rows.append(
            {
                "advertiser": it["page_name"],
                "ad_id": ad_id,
                "text": text,
                "start_date": (it.get("ad_delivery_start_time") or "")[:10] or None,
                "end_date": (it.get("ad_delivery_stop_time") or "")[:10] or None,
                "platforms": it.get("publisher_platforms") or [],
                "url": f"https://www.facebook.com/ads/library/?id={ad_id}",
                "source": "ads_archive_api",
            }
        )
    return rows


def fetch(
    api_version: str, countries: list[str], page_ids: list[str], search_terms: str | None, active_status: str, limit: int, http=mc.http_json
) -> list[dict]:
    if not re.fullmatch(r"v\d+\.\d+", api_version):
        raise mc.MktError("--api-version must look like v25.0")
    if not countries:
        raise mc.MktError("--countries (ISO codes of the countries reached) is required")
    if not page_ids and not search_terms:
        raise mc.MktError("Give --page-ids or --search-terms")
    if not 1 <= limit <= 5000:
        raise mc.MktError("--limit must be between 1 and 5000")
    params: dict[str, Any] = {
        "ad_reached_countries": list_param(countries),
        "ad_active_status": active_status,
        "ad_type": "ALL",
        "fields": FIELDS,
        "limit": min(limit, 100),
    }
    if page_ids:
        params["search_page_ids"] = list_param(page_ids)
    if search_terms:
        params["search_terms"] = search_terms
    url: str | None = f"https://graph.facebook.com/{api_version}/ads_archive"
    query: dict[str, Any] | None = params
    items: list[dict] = []
    while url and len(items) < limit:
        resp = http("GET", url, headers=mc.meta_auth(), params=query) or {}
        items.extend(resp.get("data", []))
        url = mc.next_page_url((resp.get("paging") or {}).get("next"), "graph.facebook.com")
        query = None  # the "next" URL already carries the parameters
    return to_rows(items[:limit])


def save_today(pdir: Path, rows: list[dict]) -> tuple[Path, int]:
    """Add the rows to today's ads_api.json (one entry per ad_id)."""
    today_file = pdir / "data" / SKILL / mc.today_str() / "ads_api.json"
    existing = mc.load_run(today_file) if today_file.is_file() else []
    merged = {str(r.get("ad_id")): r for r in existing}
    for r in rows:
        merged[str(r.get("ad_id"))] = r
    data = list(merged.values())
    return mc.save_run(pdir, SKILL, "ads_api", data), len(data)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--api-version", required=True)
    ap.add_argument("--countries", required=True)
    ap.add_argument("--page-ids", default="")
    ap.add_argument("--search-terms")
    ap.add_argument("--active-status", default="ALL", choices=["ALL", "ACTIVE", "INACTIVE"])
    ap.add_argument("--limit", type=int, default=200)
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        rows = fetch(
            args.api_version,
            [c.strip().upper() for c in args.countries.split(",") if c.strip()],
            [p.strip() for p in args.page_ids.split(",") if p.strip()],
            args.search_terms,
            args.active_status,
            args.limit,
        )
        path, total = save_today(pdir, rows)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Fetched {len(rows)} ads; {total} in today's file: {path}")


if __name__ == "__main__":
    main()
