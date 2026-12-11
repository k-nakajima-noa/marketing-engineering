"""Fetch ad-level results for two periods from the Meta Marketing API Insights (free API; ads cost money, reading does not).

Conversions are the sum of the `actions` values whose action_type equals --conversion-action
(for example offsite_conversion.fb_pixel_purchase or lead; check the names your account reports).

Needs: META_ACCESS_TOKEN (or a network secret) with ads_read, and graph.facebook.com allowed.

Usage:
  python3 fetch_meta_ads.py --data-repo PATH --product SLUG --api-version v25.0 --ad-account 1234567890 \
      --baseline 2026-10-01:2026-10-28 --recent 2026-10-29:2026-11-11 --conversion-action lead --out ads.json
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


def _insights(api_version: str, account: str, since: str, until: str, conversion_action: str, http) -> dict[str, dict]:
    params: dict[str, Any] = {
        "level": "ad",
        "fields": "ad_id,ad_name,impressions,clicks,spend,actions",
        "time_range": json.dumps({"since": since, "until": until}),
        "limit": 500,
    }
    token = mc.env_token("META_ACCESS_TOKEN")
    if token:
        params["access_token"] = token
    url: str | None = f"https://graph.facebook.com/{api_version}/act_{account}/insights"
    out: dict[str, dict] = {}
    query: dict[str, Any] | None = params
    while url:
        resp = http("GET", url, params=query) or {}
        for row in resp.get("data", []):
            conv = sum(
                int(float(a.get("value", 0))) for a in (row.get("actions") or []) if a.get("action_type") == conversion_action
            )
            clicks = int(row.get("clicks", 0))
            out[str(row["ad_id"])] = {
                "name": row.get("ad_name", ""),
                "impressions": int(row.get("impressions", 0)),
                "clicks": clicks,
                "conversions": min(conv, clicks) if clicks else conv,
                "spend": float(row.get("spend", 0) or 0),
            }
        url = (resp.get("paging") or {}).get("next")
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--api-version", required=True)
    ap.add_argument("--ad-account", required=True)
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--recent", required=True)
    ap.add_argument("--conversion-action", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        mc.require_product(args.data_repo, args.product)
        data = fetch(args.api_version, args.ad_account, args.baseline, args.recent, args.conversion_action)
        mc.write_json(args.out, data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['ads'])} ads: {args.out}")


if __name__ == "__main__":
    main()
