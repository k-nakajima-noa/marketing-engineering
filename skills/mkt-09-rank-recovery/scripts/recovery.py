"""Record a rewrite, and later check whether its queries recovered.

record: python3 recovery.py record --data-repo PATH --product SLUG --page URL --queries "q1|q2" --date YYYY-MM-DD --note "what changed"
check:  python3 recovery.py check  --data-repo PATH --product SLUG [--days 28]

check compares, for every recorded rewrite whose after period Search Console already has final
data for, the --days before the rewrite with the --days after it (the rewrite day itself is
skipped), per query: average position and clicks per day. Seasonality is taken out with the same
dates a year earlier (364 days back, same weekdays): the before value is scaled by how much clicks
changed between those dates then (Google's guide to debugging traffic drops asks for a comparison
with a similar period). A query counts as recovered when its clicks per day beat that expected
value and its average position improved. Without year-earlier data the plain before value is used
and the result says so. Results go to data/mkt-09-rank-recovery/<date>/recovery.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-09-rank-recovery"


def record(data_repo: str, product: str, page: str, queries: list[str], date: str, note: str) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not page.startswith(("http://", "https://")):
        raise mc.MktError("--page must be the full URL as Search Console reports it")
    if not queries:
        raise mc.MktError("Give at least one query")
    entry = {"type": "rewrite", "page": page, "queries": queries, "date": mc.parse_date(date, "date").isoformat(), "note": note}
    mc.append_history(pdir, SKILL, entry)
    return entry


def _stats(rows: list[dict], page: str, query: str, days: int) -> dict:
    match = [r for r in rows if r.get("page") == page and r.get("query") == query]
    clicks = sum(int(r.get("clicks", 0)) for r in match)
    imps = sum(int(r.get("impressions", 0)) for r in match)
    pos = sum(float(r.get("position", 0)) * int(r.get("impressions", 0)) for r in match) / imps if imps else None
    return {"clicks_per_day": round(clicks / days, 3), "impressions": imps, "position": None if pos is None else round(pos, 1)}


def check(data_repo: str, product: str, days: int, today: str | None = None, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not 7 <= days <= 90:
        raise mc.MktError("--days must be between 7 and 90")
    site = mc.load_config(pdir).get("gsc_property")
    if not site:
        raise mc.MktError("config.json gsc_property is not set")
    last = mc.gsc_last_data_date(site, today=today, http=http)
    results, waiting = [], []
    for e in mc.read_history(pdir, SKILL):
        if e.get("type") != "rewrite":
            continue
        d = dt.date.fromisoformat(e["date"])
        after_end = d + dt.timedelta(days=days)
        if after_end > last:
            waiting.append({"page": e["page"], "date": e["date"], "data_until": last.isoformat(), "needs_data_until": after_end.isoformat()})
            continue
        before = mc.range_ending(d - dt.timedelta(days=1), days)
        after = mc.range_ending(after_end, days)
        filt = [{"dimension": "page", "operator": "equals", "expression": e["page"]}]
        rows = {}
        for label, period in (("before", before), ("after", after), ("year_before", mc.shift_range(before, 364)), ("year_after", mc.shift_range(after, 364))):
            a0, a1 = mc.parse_range(period)
            rows[label] = mc.gsc_query(site, a0, a1, ["query", "page"], filters=filt, http=http)
        per_query = []
        for q in e["queries"]:
            st = {k: _stats(v, e["page"], q, days) for k, v in rows.items()}
            b, a = st["before"], st["after"]
            yb, ya = st["year_before"], st["year_after"]
            if yb["impressions"] and ya["impressions"] and yb["clicks_per_day"]:
                factor = ya["clicks_per_day"] / yb["clicks_per_day"]
                expected, seasonal = round(b["clicks_per_day"] * factor, 3), True
            else:
                expected, seasonal = b["clicks_per_day"], False
            recovered = (
                a["clicks_per_day"] > expected
                and a["position"] is not None
                and (b["position"] is None or a["position"] < b["position"])
            )
            per_query.append({"query": q, "before": b, "after": a, "year_earlier": {"before": yb, "after": ya},
                              "expected_clicks_per_day": expected, "seasonality_used": seasonal, "recovered": recovered})
        results.append({"page": e["page"], "rewrite_date": e["date"], "note": e.get("note", ""), "queries": per_query})
    out = {"days": days, "data_until": last.isoformat(), "checked": results, "waiting": waiting}
    mc.save_run(pdir, SKILL, "recovery", out)
    return out


def summarize(out: dict) -> str:
    lines = []
    for r in out["checked"]:
        ok = sum(1 for q in r["queries"] if q["recovered"])
        lines.append(f"- {r['page']} (rewritten {r['rewrite_date']}): {ok}/{len(r['queries'])} queries recovered")
        for q in r["queries"]:
            season = "seasonality taken out" if q["seasonality_used"] else "no year-earlier data, seasonality not taken out"
            lines.append(
                f"    {q['query']}: position {q['before']['position']} -> {q['after']['position']}, "
                f"clicks/day {q['before']['clicks_per_day']} -> {q['after']['clicks_per_day']} "
                f"(expected without the rewrite {q['expected_clicks_per_day']}; {season})"
            )
    for w in out["waiting"]:
        lines.append(f"- {w['page']}: Search Console has final data until {w['data_until']}; needs it until {w['needs_data_until']}")
    return "\n".join(lines) or "No rewrites recorded"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["record", "check"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--page")
    ap.add_argument("--queries", default="", help="Queries separated by |")
    ap.add_argument("--date")
    ap.add_argument("--note", default="")
    ap.add_argument("--days", type=int, default=28)
    args = ap.parse_args()
    try:
        if args.action == "record":
            if not args.page or not args.date:
                raise mc.MktError("record needs --page, --queries and --date")
            e = record(args.data_repo, args.product, args.page, [q.strip() for q in args.queries.split("|") if q.strip()], args.date, args.note)
            print(f"Recorded rewrite of {e['page']} on {e['date']} for {len(e['queries'])} queries")
        else:
            print(summarize(check(args.data_repo, args.product, args.days)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
