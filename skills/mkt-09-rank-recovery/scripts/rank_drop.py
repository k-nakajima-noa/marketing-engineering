"""Find pages and queries whose Search Console position and clicks fell.

Fetches query x page rows for two periods (or reads them from files) and, for every pair that
had clicks before, compares clicks per day and average position. Pairs whose position got
worse and whose clicks per day fell are listed, ranked by the clicks per day lost.

Default periods: the 28 days that end on the latest day Search Console has final data for (read
from Search Console itself, because the delay varies) against the 28 days before them.

When the data is fetched here, the facts needed to rule out other causes are added too:
- the whole site's clicks and impressions in both periods and in the current period a year
  earlier (364 days back, same weekdays): a site-wide drop or a seasonal pattern shows here
- for the pages that lost the most (--check-pages, default 10): their clicks in the current
  period a year earlier, and whether the page still answers (HTTP status, redirect)

Output: data/mkt-09-rank-recovery/<date>/drops.json

Usage:
  python3 rank_drop.py --data-repo PATH --product SLUG [--previous RANGE --current RANGE] [--min-prev-clicks 1] [--check-pages 10]
  python3 rank_drop.py ... --previous-file prev.json --current-file cur.json   (gsc_fetch.py-style files; no context)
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

SKILL = "mkt-09-rank-recovery"
PERIOD_DAYS = 28  # four full weeks, so every weekday counts the same in both periods
YEAR_DAYS = 364  # 52 weeks back keeps the weekdays aligned


def _index(data: dict) -> dict[tuple[str, str], dict]:
    if not {"query", "page"} <= set(data.get("dimensions") or []):
        raise mc.MktError("Search Console data must include the query and page dimensions")
    out = {}
    for r in data.get("rows", []):
        out[(r["query"], r["page"])] = r
    return out


def compare(previous: dict, current: dict, min_prev_clicks: int = 1) -> list[dict]:
    pdays, cdays = mc.range_days(previous["period"]), mc.range_days(current["period"])
    prev, cur = _index(previous), _index(current)
    drops: list[dict[str, Any]] = []
    for key, p in prev.items():
        if int(p.get("clicks", 0)) < min_prev_clicks:
            continue
        c = cur.get(key, {"clicks": 0, "impressions": 0, "position": None})
        prev_cpd = int(p["clicks"]) / pdays
        cur_cpd = int(c.get("clicks", 0)) / cdays
        pos_prev = float(p.get("position") or 0)
        pos_cur = float(c["position"]) if c.get("position") is not None else None
        worse = pos_cur is None or pos_cur > pos_prev
        if worse and cur_cpd < prev_cpd:
            drops.append(
                {
                    "query": key[0],
                    "page": key[1],
                    "position_previous": round(pos_prev, 1),
                    "position_current": None if pos_cur is None else round(pos_cur, 1),
                    "clicks_per_day_previous": round(prev_cpd, 3),
                    "clicks_per_day_current": round(cur_cpd, 3),
                    "clicks_per_day_lost": round(prev_cpd - cur_cpd, 3),
                    "impressions_previous": int(p.get("impressions", 0)),
                    "impressions_current": int(c.get("impressions", 0)),
                }
            )
    drops.sort(key=lambda d: -d["clicks_per_day_lost"])
    return drops


def by_page(drops: list[dict]) -> list[dict]:
    pages: dict[str, dict] = {}
    for d in drops:
        p = pages.setdefault(d["page"], {"page": d["page"], "clicks_per_day_lost": 0.0, "queries": []})
        p["clicks_per_day_lost"] += d["clicks_per_day_lost"]
        p["queries"].append(d["query"])
    out = sorted(pages.values(), key=lambda p: -p["clicks_per_day_lost"])
    for p in out:
        p["clicks_per_day_lost"] = round(p["clicks_per_day_lost"], 3)
    return out


def _totals(site: str, period: str, http) -> dict:
    a, b = mc.parse_range(period)
    rows = mc.gsc_query(site, a, b, [], http=http)
    r = rows[0] if rows else {}
    days = mc.range_days(period)
    return {"period": f"{a}..{b}", "clicks": int(r.get("clicks", 0)), "impressions": int(r.get("impressions", 0)),
            "clicks_per_day": round(int(r.get("clicks", 0)) / days, 3)}


def cause_context(site: str, previous: str, current: str, top_pages: list[dict], *, http=mc.http_json, opener=None) -> dict:
    """Facts for ruling out other causes: site-wide change, last year's pattern, pages that moved or broke."""
    year_ago = mc.shift_range(current, YEAR_DAYS)
    site_totals = {"previous": _totals(site, previous, http), "current": _totals(site, current, http), "year_ago": _totals(site, year_ago, http)}
    ya, yb = mc.parse_range(year_ago)
    last_year = {mc.normalize_url(r["page"]): int(r.get("clicks", 0)) for r in mc.gsc_query(site, ya, yb, ["page"], http=http) if r.get("page")}
    days = mc.range_days(current)
    pages = []
    for p in top_pages:
        pages.append({
            "page": p["page"],
            "clicks_per_day_year_ago": round(last_year.get(mc.normalize_url(p["page"]), 0) / days, 3),
            "now": mc.url_status(p["page"], opener),
        })
    return {"site": site_totals, "pages": pages}


def run(
    data_repo: str,
    product: str,
    previous: str | None,
    current: str | None,
    previous_file: str | None,
    current_file: str | None,
    min_prev_clicks: int,
    check_pages: int = 10,
    http=mc.http_json,
    opener=None,
) -> dict:
    pdir = mc.require_product(data_repo, product)
    context = None
    if previous_file or current_file:
        if not (previous_file and current_file):
            raise mc.MktError("Give both --previous-file and --current-file")
        prev, cur = mc.unwrap_run(mc.read_input(previous_file)), mc.unwrap_run(mc.read_input(current_file))
    else:
        if bool(previous) != bool(current):
            raise mc.MktError("Give both --previous and --current, or neither for the default periods")
        site = mc.load_config(pdir).get("gsc_property")
        if not site:
            raise mc.MktError("config.json gsc_property is not set")
        if not current:
            current = mc.range_ending(mc.gsc_last_data_date(site, http=http), PERIOD_DAYS)
            previous = mc.preceding_range(current)
        pa, pb = mc.parse_range(previous)
        ca, cb = mc.parse_range(current)
        if pb >= ca:
            raise mc.MktError("The previous period must end before the current period starts")
        prev = {"period": f"{pa}..{pb}", "dimensions": ["query", "page"], "rows": mc.gsc_query(site, pa, pb, ["query", "page"], http=http)}
        cur = {"period": f"{ca}..{cb}", "dimensions": ["query", "page"], "rows": mc.gsc_query(site, ca, cb, ["query", "page"], http=http)}
    drops = compare(prev, cur, min_prev_clicks)
    pages = by_page(drops)
    if not (previous_file and current_file):
        context = cause_context(site, f"{pa}:{pb}", f"{ca}:{cb}", pages[:check_pages], http=http, opener=opener)
    result = {"previous_period": prev["period"], "current_period": cur["period"], "drops": drops, "pages": pages, "context": context}
    mc.save_run(pdir, SKILL, "drops", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['previous_period']} -> {result['current_period']}: {len(result['drops'])} query/page pairs fell"]
    for p in result["pages"][:15]:
        lines.append(f"- {p['page']}: -{p['clicks_per_day_lost']} clicks/day ({len(p['queries'])} queries, e.g. {', '.join(p['queries'][:3])})")
        # the worst queries of the page with their positions, so the drop can be reported as it is
        worst = sorted((d for d in result["drops"] if d["page"] == p["page"]), key=lambda d: -d["clicks_per_day_lost"])[:3]
        for d in worst:
            lines.append(
                f"    {d['query']}: position {d['position_previous']} -> {d['position_current']}, "
                f"clicks/day {d['clicks_per_day_previous']} -> {d['clicks_per_day_current']}"
            )
    ctx = result.get("context")
    if ctx:
        s = ctx["site"]
        lines.append(
            f"Whole site, clicks/day: previous {s['previous']['clicks_per_day']} -> current {s['current']['clicks_per_day']}; "
            f"same period a year ago {s['year_ago']['clicks_per_day']}"
        )
        for p in ctx["pages"]:
            now = p["now"]
            state = now.get("error") or f"HTTP {now.get('status')}" + (f", redirects to {now['final_url']}" if now.get("redirected") else "")
            lines.append(f"- {p['page']}: a year ago {p['clicks_per_day_year_ago']} clicks/day; now {state}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--previous")
    ap.add_argument("--current")
    ap.add_argument("--previous-file")
    ap.add_argument("--current-file")
    ap.add_argument("--min-prev-clicks", type=int, default=1)
    ap.add_argument("--check-pages", type=int, default=10, help="Pages (most clicks lost first) to check for last year's clicks and HTTP status")
    args = ap.parse_args()
    try:
        if not 0 <= args.check_pages <= 50:
            raise mc.MktError("--check-pages must be between 0 and 50")
        print(summarize(run(args.data_repo, args.product, args.previous, args.current, args.previous_file, args.current_file, args.min_prev_clicks, args.check_pages)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
