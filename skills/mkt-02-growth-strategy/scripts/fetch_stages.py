"""Count people per funnel stage from GA4 for two periods (free) and save them for funnel.py.

Uses funnel_stages and funnel_ga4_events (stage -> GA4 event name) from config.json. People are
counted with GA4's funnel report (closed funnel): a person counts at a stage only after the
stages before it, in order, as in GA4's funnel exploration.
With --segment-dimension (e.g. sessionDefaultChannelGroup) the counts are also split by that dimension.

Periods: without --current, the last 28 full days (GA4 data takes about a day) are compared
with the 28 days before them, so both periods have the same number of days and weekdays. The
same 28 days a year earlier (364 days back, same weekdays) are counted too, to see seasonality;
GA4 keeps funnel data for 2 months unless data retention is set to 14 months, so without that
setting the year-earlier counts are reported as not available.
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
        periods["year_ago"] = mc.parse_range(mc.shift_range(current, 364))
    out: dict = {"stages": stages, "truncated_segments": False}
    for key, (a, b) in periods.items():
        funnel = mc.ga4_funnel(cfg["ga4_property_id"], a, b, mapping, breakdown=segment_dimension, http=http)
        out[key] = {"label": f"{a}..{b}", "counts": funnel["total"]}
        if segment_dimension:
            out.setdefault("_by", {})[key] = funnel["by"]
            out["truncated_segments"] = out["truncated_segments"] or funnel["truncated"]
    year = out.get("year_ago")
    if year and not year["counts"].get(stages[0]):
        out["year_ago"] = None
        out["year_ago_note"] = "No data a year earlier. " + mc.GA4_RETENTION_NOTE
    by = out.pop("_by", None)
    if by:
        out["segments"] = {}
        for name, counts in by["current"].items():
            seg = {"current": {"label": out["current"]["label"], "counts": counts}}
            if "previous" in by and name in by["previous"]:
                seg["previous"] = {"label": out["previous"]["label"], "counts": by["previous"][name]}
            out["segments"][name] = seg
    return out


def run(data_repo: str, product: str, current: str | None, previous: str | None, segment_dimension: str | None, http=mc.http_json) -> Path:
    pdir = mc.require_product(data_repo, product)
    if previous and not current:
        raise mc.MktError("--previous needs --current")
    if not current:
        current = mc.trailing_range(28, mc.GA4_DELAY_DAYS)
        previous = mc.preceding_range(current)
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
