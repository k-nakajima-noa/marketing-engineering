"""Build the funnel.py input from GA4 for two periods (free).

Uses funnel_stages and funnel_ga4_events (stage -> GA4 event name) from config.json.
With --segment-dimension (e.g. sessionDefaultChannelGroup) the counts are also split by that dimension.

Usage:
  python3 fetch_stages.py --data-repo PATH --product SLUG --current 2026-11-01:2026-11-30 \
      [--previous 2026-10-01:2026-10-31] [--segment-dimension sessionDefaultChannelGroup] --out stages.json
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--current", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--segment-dimension")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    try:
        mc.write_json(args.out, build(args.data_repo, args.product, args.current, args.previous, args.segment_dimension))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved: {args.out}")


if __name__ == "__main__":
    main()
