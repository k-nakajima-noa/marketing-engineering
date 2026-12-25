"""Count people per funnel stage from GA4 for two periods (free) and save them for funnel.py.

Uses funnel_stages and funnel_ga4_events (stage -> GA4 event name) from config.json.
With --segment-dimension (e.g. sessionDefaultChannelGroup) the counts are also split by that dimension.

Periods: without --current, the last full month is compared with the month before it.
With --current and no --previous, only the current period is counted (first run).

Output: data/mkt-02-growth-strategy/<date>/stages.json (funnel.py reads the latest one by default).

Usage:
  python3 fetch_stages.py --data-repo PATH --product SLUG [--current 2026-11-01:2026-11-30 [--previous 2026-10-01:2026-10-31]] \
      [--segment-dimension sessionDefaultChannelGroup]
Credentials: GOOGLE_ACCESS_TOKEN, or GOOGLE_REFRESH_TOKEN + GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET,
             or a network secret for analyticsdata.googleapis.com.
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

SKILL = "mkt-02-growth-strategy"

def build(data_repo: str, product: str, current: str, previous: str | None, segment_dimension: str | None, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    cfg = mc.load_config(pdir)
    missing = mc.missing_config(cfg, ["ga4_property_id", "funnel_stages", "funnel_ga4_events"])
    if missing:
        raise mc.MktError("config.json keys not set: " + ", ".join(missing))
    stages = cfg["funnel_stages"]
    events = cfg["funnel_ga4_events"]
    lacking = [s for s in stages if s not in events]
    if lacking:
        raise mc.MktError("funnel_ga4_events has no event for: " + ", ".join(lacking))
    mapping = {s: events[s] for s in stages}
    periods = {"current": mc.parse_range(current)}
    if previous:
        periods["previous"] = mc.parse_range(previous)
    out: dict = {"stages": stages}
    for key, (a, b) in periods.items():
        out[key] = {"label": f"{a}..{b}", "counts": mc.ga4_stage_users(cfg["ga4_property_id"], a, b, mapping, http=http)}
    if segment_dimension:
        per = {
            key: mc.ga4_stage_users(cfg["ga4_property_id"], a, b, mapping, extra_dimension=segment_dimension, http=http)
            for key, (a, b) in periods.items()
        }
        out["segments"] = {}
        for name, counts in per["current"].items():
            seg = {"current": {"label": out["current"]["label"], "counts": counts}}
            if "previous" in per and name in per["previous"]:
                seg["previous"] = {"label": out["previous"]["label"], "counts": per["previous"][name]}
            out["segments"][name] = seg
    return out


def run(data_repo: str, product: str, current: str | None, previous: str | None, segment_dimension: str | None, http=mc.http_json) -> Path:
    pdir = mc.require_product(data_repo, product)
    if previous and not current:
        raise mc.MktError("--previous needs --current")
    if not current:
        current, previous = mc.month_range(1), mc.month_range(2)
    data = build(data_repo, product, current, previous, segment_dimension, http=http)
    return mc.save_run(pdir, SKILL, "stages", data)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--current", help="YYYY-MM-DD:YYYY-MM-DD (default: last full month)")
    ap.add_argument("--previous", help="YYYY-MM-DD:YYYY-MM-DD (default: the month before, when --current is not given)")
    ap.add_argument("--segment-dimension")
    args = ap.parse_args()
    try:
        path = run(args.data_repo, args.product, args.current, args.previous, args.segment_dimension)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved: {path}")


if __name__ == "__main__":
    main()
