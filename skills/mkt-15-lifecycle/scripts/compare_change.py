"""Did a change raise the sign-up or first-use rate?

Numbers come from one of:
- GA4, for a before/after comparison of one landing page (--page and --change-date): GA4's funnel
  report (closed funnel) from --from-stage to --to-stage, for people whose --from-stage happened
  in a session that landed on that page (the path without the query string). Visitors are the
  people at --from-stage, conversions the people who then went through every stage up to
  --to-stage (stage names and events from config.json funnel_stages / funnel_ga4_events). The
  same before and after dates a year earlier (364 days back) are fetched too: if the rate moved
  the same way then, the change may be seasonal.
  Before = the --days days before the change day, after = the --days days after it (the change
  day itself is left out, because it mixes both versions). The after period must have ended.
- --input, for an A/B test or numbers from elsewhere:
{"design": "ab" | "before_after",
 "metric": "signup rate",
 "control":   {"label": "before / A", "visitors": 4000, "conversions": 120},
 "treatment": {"label": "after / B",  "visitors": 3800, "conversions": 150}}

Tests both directions (better and worse) with one-sided two-proportion tests and splits alpha
between them (alpha/2 each), so the overall false-alarm rate stays at alpha.
A before/after comparison is not randomised: seasonality, campaigns or traffic mix can cause
the difference. The result says so; an A/B test is preferred when the site supports it.

Output: data/mkt-13-cvr-improvement/<date>/<--name>.json

Usage:
  python3 compare_change.py --data-repo PATH --product SLUG --page /lp-a --change-date 2026-11-10 \
      [--days 28] [--from-stage visit] [--to-stage signup] --name lp-a-headline
  python3 compare_change.py --data-repo PATH --product SLUG --input result.json [--name change] [--alpha 0.05]
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import urllib.parse
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-13-cvr-improvement"


def _group(g: object, label: str) -> dict:
    if not isinstance(g, dict):
        raise mc.MktError(f"{label} is missing")
    for k in ("visitors", "conversions"):
        v = g.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise mc.MktError(f"{label}: {k} must be a non-negative integer")
    if g["conversions"] > g["visitors"]:
        raise mc.MktError(f"{label}: conversions exceed visitors")
    return g


def compare(data: object, alpha: float) -> dict:
    if not (0 < alpha < 0.5):
        raise mc.MktError("alpha must be between 0 and 0.5")
    if not isinstance(data, dict) or data.get("design") not in ("ab", "before_after"):
        raise mc.MktError("design must be 'ab' or 'before_after'")
    c = _group(data.get("control"), "control")
    t = _group(data.get("treatment"), "treatment")
    better = mc.proportion_test(t["conversions"], t["visitors"], c["conversions"], c["visitors"], "greater")
    worse = mc.proportion_test(t["conversions"], t["visitors"], c["conversions"], c["visitors"], "less")
    if not better["valid"]:
        verdict = f"not enough data ({better['reason']})"
    elif better["p_value"] < alpha / 2:
        verdict = "better"
    elif worse["p_value"] < alpha / 2:
        verdict = "worse"
    else:
        verdict = "no clear difference"
    caveat = (
        "Before/after is not randomised; check for campaigns, seasonality and traffic-mix changes before crediting the change."
        if data["design"] == "before_after"
        else ""
    )
    year = data.get("year_ago") if isinstance(data.get("year_ago"), dict) else None
    year_rates = None
    if year:
        yb, ya = _group(year.get("before"), "year_ago.before"), _group(year.get("after"), "year_ago.after")
        year_rates = {
            "before": yb["conversions"] / yb["visitors"] if yb["visitors"] else None,
            "after": ya["conversions"] / ya["visitors"] if ya["visitors"] else None,
        }
    return {
        "design": data["design"],
        "metric": data.get("metric", ""),
        "alpha": alpha,
        "year_ago_rates": year_rates,
        "year_ago_note": data.get("year_ago_note"),
        "control": {**c, "rate": better["rate_b"]},
        "treatment": {**t, "rate": better["rate_a"]},
        "p_better": better["p_value"],
        "p_worse": worse["p_value"],
        "verdict": verdict,
        "caveat": caveat,
    }


def from_ga4(
    pdir: Path, page: str, change_date: str, days: int, from_stage: str | None, to_stage: str | None, http=mc.http_json, today: str | None = None
) -> dict:
    """Before/after numbers for one landing page from GA4."""
    cfg = mc.load_config(pdir)
    missing = mc.missing_config(cfg, ["ga4_property_id", "funnel_stages", "funnel_ga4_events"])
    if missing:
        raise mc.MktError("config.json keys not set: " + ", ".join(missing))
    stages, events = cfg["funnel_stages"], cfg["funnel_ga4_events"]
    a_stage, b_stage = from_stage or stages[0], to_stage or stages[1]
    for st in (a_stage, b_stage):
        if st not in stages or st not in events:
            raise mc.MktError(f"Stage '{st}' is not in funnel_stages with an event in funnel_ga4_events")
    if stages.index(a_stage) >= stages.index(b_stage):
        raise mc.MktError("--from-stage must come before --to-stage in funnel_stages")
    if not 7 <= days <= 90:
        raise mc.MktError("--days must be between 7 and 90")
    d = mc.parse_date(change_date, "--change-date")
    after = f"{(d + dt.timedelta(days=1)).isoformat()}:{(d + dt.timedelta(days=days)).isoformat()}"
    before = mc.preceding_range(f"{d.isoformat()}:{d.isoformat()}", days)
    last_complete = mc.parse_date(today or mc.today_str(), "today") - dt.timedelta(days=mc.GA4_DELAY_DAYS)
    if mc.parse_range(after)[1] > last_complete.isoformat():
        raise mc.MktError(f"The after period ({after}) has not ended with complete data yet; run again after {(d + dt.timedelta(days=days + mc.GA4_DELAY_DAYS)).isoformat()}")
    path = urllib.parse.urlsplit(page).path or page
    chain = stages[stages.index(a_stage) : stages.index(b_stage) + 1]
    mapping = {st: events[st] for st in chain}
    groups = {}
    windows = (("before", before), ("after", after), ("year_ago_before", mc.shift_range(before, 364)), ("year_ago_after", mc.shift_range(after, 364)))
    for label, period in windows:
        s, e = mc.parse_range(period)
        counts = mc.ga4_funnel(cfg["ga4_property_id"], s, e, mapping, landing_page=path, http=http)["total"]
        groups[label] = {"label": f"{label} {s}..{e}", "visitors": counts[a_stage], "conversions": counts[b_stage]}
    if groups["before"]["visitors"] == 0:
        raise mc.MktError(f"GA4 has no visitors on {path} before the change ({before}). Check the path; " + mc.GA4_RETENTION_NOTE)
    out = {
        "design": "before_after",
        "metric": f"{a_stage} -> {b_stage} on {path}",
        "control": groups["before"],
        "treatment": groups["after"],
    }
    if groups["year_ago_before"]["visitors"] and groups["year_ago_after"]["visitors"]:
        out["year_ago"] = {"before": groups["year_ago_before"], "after": groups["year_ago_after"]}
    else:
        out["year_ago_note"] = "No data for the same dates a year earlier. " + mc.GA4_RETENTION_NOTE
    return out


def run(data_repo: str, product: str, input_path: str | None, name: str, alpha: float, ga4: dict | None = None, http=mc.http_json) -> dict:
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise mc.MktError("--name may contain lowercase letters, digits, _ and -")
    pdir = mc.require_product(data_repo, product)
    if bool(input_path) == bool(ga4):
        raise mc.MktError("Give either --input, or --page with --change-date")
    data = mc.read_input(input_path) if input_path else from_ga4(pdir, http=http, **(ga4 or {}))
    result = compare(data, alpha)
    mc.save_run(pdir, SKILL, name, result)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input")
    ap.add_argument("--page", help="Landing page path, e.g. /lp-a (a query string is ignored)")
    ap.add_argument("--change-date", help="The day the change went live (YYYY-MM-DD)")
    ap.add_argument("--days", type=int, default=28, help="Days before and after the change (default 28)")
    ap.add_argument("--from-stage", help="Default: the first stage in funnel_stages")
    ap.add_argument("--to-stage", help="Default: the second stage in funnel_stages")
    ap.add_argument("--name", default="change")
    ap.add_argument("--alpha", type=float, default=0.05)
    args = ap.parse_args()
    try:
        ga4 = None
        if args.page or args.change_date:
            if not (args.page and args.change_date):
                raise mc.MktError("--page and --change-date go together")
            ga4 = {"page": args.page, "change_date": args.change_date, "days": args.days, "from_stage": args.from_stage, "to_stage": args.to_stage}
        r = run(args.data_repo, args.product, args.input, args.name, args.alpha, ga4)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

    def pct(v):
        return "-" if v is None else f"{v * 100:.2f}%"

    print(f"{r['metric'] or 'rate'}: {pct(r['control']['rate'])} -> {pct(r['treatment']['rate'])}: {r['verdict']}")
    if r.get("year_ago_rates"):
        y = r["year_ago_rates"]
        print(f"Same dates a year earlier: {pct(y['before'])} -> {pct(y['after'])}")
    elif r.get("year_ago_note"):
        print(r["year_ago_note"])
    if r["caveat"]:
        print(r["caveat"])


if __name__ == "__main__":
    main()
