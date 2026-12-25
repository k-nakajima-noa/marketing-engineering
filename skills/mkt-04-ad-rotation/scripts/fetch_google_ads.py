"""Fetch ad-level results for two periods from the Google Ads API (free API; ads cost money, reading does not).

Google Ads can report fractional conversions; they are rounded down to whole numbers for the test.

Needs: Google OAuth credentials with the adwords scope (GOOGLE_REFRESH_TOKEN + GOOGLE_CLIENT_ID +
GOOGLE_CLIENT_SECRET, or GOOGLE_ACCESS_TOKEN), a developer token (GOOGLE_ADS_DEVELOPER_TOKEN, or a
network secret for googleads.googleapis.com with the header developer-token), optionally the
manager account ID (GOOGLE_ADS_LOGIN_CUSTOMER_ID), and googleads.googleapis.com and
oauth2.googleapis.com allowed.

Usage:
  python3 fetch_google_ads.py --data-repo PATH --product SLUG --api-version v22 --customer-id 1234567890 \
      [--baseline 2026-10-01:2026-10-28 --recent 2026-10-29:2026-11-11]

Without --baseline and --recent: the last 14 full days against the 28 days before them.
Output: data/mkt-04-ad-rotation/<date>/ads.json (fatigue.py reads the latest one by default).
Check the current API version in the official documentation and pass it as --api-version.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-04-ad-rotation"
GAQL = (
    "SELECT ad_group_ad.ad.id, ad_group_ad.ad.name, ad_group_ad.status, "
    "metrics.impressions, metrics.clicks, metrics.conversions, metrics.cost_micros "
    "FROM ad_group_ad WHERE segments.date BETWEEN '{start}' AND '{end}'"
)


def _headers() -> dict:
    tok = mc.google_access_token()
    if not tok:
        raise mc.MktError("Google OAuth credentials are not set (GOOGLE_REFRESH_TOKEN, GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET)")
    headers = {"Authorization": f"Bearer {tok}"}
    dev = mc.env_token("GOOGLE_ADS_DEVELOPER_TOKEN")
    if dev:  # otherwise a network secret for googleads.googleapis.com adds the developer-token header
        headers["developer-token"] = dev
    login = mc.env_token("GOOGLE_ADS_LOGIN_CUSTOMER_ID")
    if login:
        headers["login-customer-id"] = login.replace("-", "")
    return headers


def _report(api_version: str, customer: str, start: str, end: str, http) -> dict[str, dict]:
    url = f"https://googleads.googleapis.com/{api_version}/customers/{customer}/googleAds:search"
    body: dict = {"query": GAQL.format(start=start, end=end)}
    headers = _headers()
    out: dict[str, dict] = {}
    while True:
        resp = http("POST", url, headers=headers, body=body, idempotent=True) or {}  # a report: safe to repeat
        for row in resp.get("results", []):
            ad = (row.get("adGroupAd") or {}).get("ad") or {}
            m = row.get("metrics") or {}
            aid = str(ad.get("id", ""))
            if not aid:
                continue
            agg = out.setdefault(
                aid,
                {
                    "name": ad.get("name", ""),
                    "status": (row.get("adGroupAd") or {}).get("status", ""),
                    "impressions": 0,
                    "clicks": 0,
                    "conversions": 0.0,
                    "spend": 0.0,
                },
            )
            agg["impressions"] += int(m.get("impressions", 0))
            agg["clicks"] += int(m.get("clicks", 0))
            agg["conversions"] += float(m.get("conversions", 0) or 0)
            agg["spend"] += int(m.get("costMicros", 0)) / 1_000_000
        token = resp.get("nextPageToken")
        if not token:
            break
        body = {**body, "pageToken": token}
    for v in out.values():
        v["conversions"] = min(int(v["conversions"]), v["clicks"]) if v["clicks"] else int(v["conversions"])
    return out


def fetch(api_version: str, customer: str, baseline: str, recent: str, http=mc.http_json) -> dict:
    if not re.fullmatch(r"v\d+", api_version):
        raise mc.MktError("--api-version must look like v22")
    customer = customer.replace("-", "")
    if not re.fullmatch(r"\d{10}", customer):
        raise mc.MktError("--customer-id is the 10-digit customer ID")
    b0, b1 = mc.parse_range(baseline)
    r0, r1 = mc.parse_range(recent)
    if b1 >= r0:
        raise mc.MktError("The baseline must end before the recent period starts")
    base = _report(api_version, customer, b0, b1, http)
    rec = _report(api_version, customer, r0, r1, http)
    ads = [
        {
            "ad_id": aid,
            "name": r["name"] or base[aid]["name"],
            "status": r["status"],
            "baseline": {k: base[aid][k] for k in ("impressions", "clicks", "conversions", "spend")},
            "recent": {k: r[k] for k in ("impressions", "clicks", "conversions", "spend")},
        }
        for aid, r in rec.items()
        if aid in base
    ]
    return {"baseline_label": f"{b0}..{b1}", "recent_label": f"{r0}..{r1}", "source": "google_ads", "ads": ads}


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
    ap.add_argument("--customer-id", required=True)
    ap.add_argument("--baseline", help="YYYY-MM-DD:YYYY-MM-DD (default: the 28 days before --recent)")
    ap.add_argument("--recent", help="YYYY-MM-DD:YYYY-MM-DD (default: the last 14 full days)")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        data = fetch(args.api_version, args.customer_id, *periods(args.baseline, args.recent))
        path = mc.save_run(pdir, SKILL, "ads", data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['ads'])} ads with both periods: {path}")


if __name__ == "__main__":
    main()
