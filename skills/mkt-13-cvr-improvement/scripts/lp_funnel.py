"""Drop-off from landing page to sign-up and first use, per landing page.

Data: GA4's funnel report for --period, split by landing page (the path of the session's first
page, without the query string, so visits with ?utm_... count for the same page). People count at
a stage only after the stages before it, in order (a closed funnel). Or a file in the same shape:
{"period": "...", "pages": {"/lp-a": {"visit": 1000, "signup": 50, ...}}}

For each page and step: conversion, and "lost users" = people who entered the step minus people
who passed it. Pages are ranked by the users lost at their worst step, so the fix with the most
people behind it comes first. Pages with fewer than --min-visits users at the first stage are
listed separately (too little data to judge).

Output: data/mkt-13-cvr-improvement/<date>/lp_funnel.json

Usage:
  python3 lp_funnel.py --data-repo PATH --product SLUG [--period 2026-11-01:2026-11-30] [--min-visits 100]   (default: last full month)
  python3 lp_funnel.py --data-repo PATH --product SLUG --input pages.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-13-cvr-improvement"
DIMENSION = "landingPage"


def analyze(stages: list[str], pages: dict, min_visits: int) -> dict:
    ranked, thin = [], []
    for page, counts in pages.items():
        vals = [int(counts.get(s, 0)) for s in stages]
        if vals[0] < min_visits:
            thin.append({"page": page, "visits": vals[0]})
            continue
        steps: list[dict[str, Any]] = []
        for i in range(len(stages) - 1):
            entered, passed = vals[i], min(vals[i + 1], vals[i])
            steps.append(
                {
                    "from": stages[i],
                    "to": stages[i + 1],
                    "entered": entered,
                    "passed": passed,
                    "rate": passed / entered if entered else None,
                    "lost": entered - passed,
                }
            )
        worst = max(steps, key=lambda s: s["lost"])
        ranked.append({"page": page, "visits": vals[0], "steps": steps, "worst_step": f"{worst['from']}->{worst['to']}", "worst_lost": worst["lost"]})
    ranked.sort(key=lambda p: -p["worst_lost"])
    thin.sort(key=lambda p: -p["visits"])
    return {"stages": stages, "min_visits": min_visits, "pages": ranked, "too_little_data": thin}


def run(data_repo: str, product: str, period: str | None, input_path: str | None, min_visits: int, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    cfg = mc.load_config(pdir)
    stages = cfg.get("funnel_stages") or []
    if len(stages) < 2:
        raise mc.MktError("config.json funnel_stages needs at least two stages")
    if period and input_path:
        raise mc.MktError("Give --period or --input, not both")
    if not input_path:
        period = period or mc.month_range(1)
    if min_visits < 0:
        raise mc.MktError("--min-visits must not be negative")
    truncated = False
    if input_path:
        data = mc.read_input(input_path)
        if not isinstance(data, dict) or not isinstance(data.get("pages"), dict):
            raise mc.MktError("The input needs a 'pages' object")
        label, pages = data.get("period", ""), data["pages"]
    else:
        missing = mc.missing_config(cfg, ["ga4_property_id", "funnel_ga4_events"])
        if missing:
            raise mc.MktError("config.json keys not set: " + ", ".join(missing))
        mapping = {s: cfg["funnel_ga4_events"][s] for s in stages if s in cfg["funnel_ga4_events"]}
        if len(mapping) != len(stages):
            raise mc.MktError("funnel_ga4_events must have an event for every stage")
        a, b = mc.parse_range(period or "")
        label = f"{a}..{b}"
        funnel = mc.ga4_funnel(cfg["ga4_property_id"], a, b, mapping, breakdown=DIMENSION, http=http)
        pages, truncated = funnel["by"], funnel["truncated"]
    result = {"period": label, "truncated": truncated if not input_path else False, **analyze(stages, pages, min_visits)}
    mc.save_run(pdir, SKILL, "lp_funnel", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['period']}: {len(result['pages'])} landing pages with at least {result['min_visits']} visits"]
    for p in result["pages"][:10]:
        rates = ", ".join(f"{s['from']}->{s['to']} {s['rate'] * 100:.1f}%" if s["rate"] is not None else f"{s['from']}->{s['to']} -" for s in p["steps"])
        lines.append(f"- {p['page']} ({p['visits']} visits): worst {p['worst_step']} loses {p['worst_lost']} | {rates}")
    if result["too_little_data"]:
        lines.append(f"Too little data: {len(result['too_little_data'])} pages")
    if result.get("truncated"):
        lines.append(f"GA4 returned the first {mc.GA4_FUNNEL_BREAKDOWN_LIMIT} landing pages only")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--period")
    ap.add_argument("--input")
    ap.add_argument("--min-visits", type=int, default=100)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.period, args.input, args.min_visits)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
