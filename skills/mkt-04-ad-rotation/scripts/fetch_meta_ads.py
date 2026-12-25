"""Fetch ad-level results for two periods from the Meta Marketing API Insights (free API; ads cost money, reading does not).

Conversions are the sum of the `actions` values whose action_type equals --conversion-action
(for example offsite_conversion.fb_pixel_purchase or lead; check the names your account reports).

Needs: META_ACCESS_TOKEN (or a network secret) with ads_read, and graph.facebook.com allowed.

Usage:
  python3 fetch_meta_ads.py --data-repo PATH --product SLUG --api-version v25.0 --ad-account 1234567890 \
      [--baseline 2026-10-01:2026-10-28 --recent 2026-10-29:2026-11-11] --conversion-action lead

Without --baseline and --recent: the last 14 full days against the 28 days before them.
Output: data/mkt-04-ad-rotation/<date>/ads.json (fatigue.py reads the latest one by default).
"""

from __future__ import annotations

import argparse
import json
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

SKILL = "mkt-04-ad-rotation"

def _insights(api_version: str, account: str, since: str, until: str, conversion_action: str, http) -> dict[str, dict]:
    params: dict[str, Any] = {
        "level": "ad",
        "fields": "ad_id,ad_name,impressions,clicks,spend,actions",
        "time_range": json.dumps({"since": since, "until": until}),
        "limit": 500,
    }
    url: str | None = f"https://graph.facebook.com/{api_version}/act_{account}/insights"
    out: dict[str, dict] = {}
    query: dict[str, Any] | None = params
    while url:
        resp = http("GET", url, headers=mc.meta_auth(), params=query) or {}
        for row in resp.get("data", []):
            conv = sum(int(float(a.get("value", 0))) for a in (row.get("actions") or []) if a.get("action_type") == conversion_action)
            clicks = int(row.get("clicks", 0))
            out[str(row["ad_id"])] = {
                "name": row.get("ad_name", ""),
                "impressions": int(row.get("impressions", 0)),
                "clicks": clicks,
                "conversions": min(conv, clicks) if clicks else conv,
                "spend": float(row.get("spend", 0) or 0),
            }
        url = mc.next_page_url((resp.get("paging") or {}).get("next"), "graph.facebook.com")
        query = None
    return out


def fetch(api_version: str, account: str, baseline: str, recent: str, conversion_action: str, http=mc.http_json) -> dict:
    if not re.fullmatch(r"v\d+\.\d+", api_version):
        raise mc.MktError("--api-version must look like v25.0")
    if not re.fullmatch(r"\d+", account):
        raise mc.MktError("--ad-account is the numeric ad account ID (without act_)")
    if not conversion_action:
        raise mc.MktError("--conversion-action is required")
    b0, b1 = mc.parse_range(baseline)
    r0, r1 = mc.parse_range(recent)
    if b1 >= r0:
        raise mc.MktError("The baseline must end before the recent period starts")
    base = _insights(api_version, account, b0, b1, conversion_action, http)
    rec = _insights(api_version, account, r0, r1, conversion_action, http)
    ads = []
    for aid, r in rec.items():
        if aid not in base:
            continue  # new ads have no baseline to compare with
        b = base[aid]
        ads.append(
            {
                "ad_id": aid,
                "name": r["name"] or b["name"],
                "status": "",
                "baseline": {k: b[k] for k in ("impressions", "clicks", "conversions", "spend")},
                "recent": {k: r[k] for k in ("impressions", "clicks", "conversions", "spend")},
            }
        )
    return {"baseline_label": f"{b0}..{b1}", "recent_label": f"{r0}..{r1}", "source": "meta_insights", "ads": ads}


# The rule in SKILL.md: the last 14 full days against the 28 days before them (long enough to
# collect conversions, short enough to react). Yesterday is the last full day.
RECENT_DAYS = 14
BASELINE_DAYS = 28


def periods(baseline: str | None, recent: str | None) -> tuple[str, str]:
    if bool(baseline) != bool(recent):
        raise mc.MktError("Give both --baseline and --recent, or neither for the default periods")
    if recent and baseline:
        return baseline, recent
    recent = mc.trailing_range(RECENT_DAYS, 1)
    return mc.preceding_range(recent, BASELINE_DAYS), recent


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--api-version", required=True)
    ap.add_argument("--ad-account", required=True)
    ap.add_argument("--baseline", help="YYYY-MM-DD:YYYY-MM-DD (default: the 28 days before --recent)")
    ap.add_argument("--recent", help="YYYY-MM-DD:YYYY-MM-DD (default: the last 14 full days)")
    ap.add_argument("--conversion-action", required=True)
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        data = fetch(args.api_version, args.ad_account, *periods(args.baseline, args.recent), args.conversion_action)
        path = mc.save_run(pdir, SKILL, "ads", data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['ads'])} ads with both periods: {path}")


if __name__ == "__main__":
    main()
