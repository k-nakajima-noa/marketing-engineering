"""Find pages and queries whose Search Console position and clicks fell.

Fetches query x page rows for two periods (or reads them from files) and, for every pair that
had clicks before, compares clicks per day and average position. Pairs whose position got
worse and whose clicks per day fell are listed, ranked by the clicks per day lost.

Output: data/mkt-09-rank-recovery/<date>/drops.json

Usage:
  python3 rank_drop.py --data-repo PATH --product SLUG --previous 2026-09-01:2026-09-28 --current 2026-10-01:2026-10-28 [--min-prev-clicks 1]
  python3 rank_drop.py ... --previous-file prev.json --current-file cur.json   (gsc_fetch.py-style files)
"""

from __future__ import annotations

import argparse
import datetime as dt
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


def _days(period: str) -> int:
    a, b = mc.parse_range(period.replace("..", ":"))
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days + 1


def _index(data: dict) -> dict[tuple[str, str], dict]:
    if not {"query", "page"} <= set(data.get("dimensions") or []):
        raise mc.MktError("Search Console data must include the query and page dimensions")
    out = {}
    for r in data.get("rows", []):
        out[(r["query"], r["page"])] = r
    return out


def compare(previous: dict, current: dict, min_prev_clicks: int = 1) -> list[dict]:
    pdays, cdays = _days(previous["period"]), _days(current["period"])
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


def run(data_repo: str, product: str, previous: str | None, current: str | None, previous_file: str | None, current_file: str | None, min_prev_clicks: int, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    if previous_file and current_file:
        prev, cur = mc.read_input(previous_file), mc.read_input(current_file)
    elif previous and current:
        site = mc.load_config(pdir).get("gsc_property")
        if not site:
            raise mc.MktError("config.json gsc_property is not set")
        pa, pb = mc.parse_range(previous)
        ca, cb = mc.parse_range(current)
        if pb >= ca:
            raise mc.MktError("The previous period must end before the current period starts")
        prev = {"period": f"{pa}..{pb}", "dimensions": ["query", "page"], "rows": mc.gsc_query(site, pa, pb, ["query", "page"], http=http)}
        cur = {"period": f"{ca}..{cb}", "dimensions": ["query", "page"], "rows": mc.gsc_query(site, ca, cb, ["query", "page"], http=http)}
    else:
        raise mc.MktError("Give --previous and --current, or --previous-file and --current-file")
    drops = compare(prev, cur, min_prev_clicks)
    result = {"previous_period": prev["period"], "current_period": cur["period"], "drops": drops, "pages": by_page(drops)}
    mc.save_run(pdir, SKILL, "drops", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['previous_period']} -> {result['current_period']}: {len(result['drops'])} query/page pairs fell"]
    for p in result["pages"][:15]:
        lines.append(f"- {p['page']}: -{p['clicks_per_day_lost']} clicks/day ({len(p['queries'])} queries, e.g. {', '.join(p['queries'][:3])})")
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
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.previous, args.current, args.previous_file, args.current_file, args.min_prev_clicks)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
