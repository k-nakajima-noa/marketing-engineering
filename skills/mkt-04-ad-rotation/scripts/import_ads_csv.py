"""Turn ad reports exported from an ads manager (any platform) into the fatigue.py input.

Export one CSV per period with one row per ad (or several rows per ad, for example per day;
they are added up). --show-periods prints the two periods to export (the same rule as the API
fetch scripts: the last 14 full days and the 28 days before them). Name the columns that hold
each value; the names differ by platform and language, so they are given as options. Report
title lines above the header are skipped; UTF-8, UTF-16 ("Excel CSV") and Shift_JIS, comma or
tab separated, are read. Numbers may contain thousands separators and currency signs; give
--decimal-comma when the export writes decimals with a comma (1.234,5). Fractional conversions
are rounded down to whole numbers for the test. Clicks should be link clicks where the platform
reports them separately.

Only ads present in both periods are kept (a new ad has no baseline to compare with).

Output: data/mkt-04-ad-rotation/<date>/ads.json (fatigue.py reads the latest one by default).

Usage:
  python3 import_ads_csv.py --data-repo PATH --product SLUG --show-periods
  python3 import_ads_csv.py --data-repo PATH --product SLUG \
      --baseline-csv base.csv --recent-csv recent.csv \
      --id-col "Ad ID" --impressions-col "Impressions" --clicks-col "Clicks" --conversions-col "Conversions" \
      [--name-col "Ad name"] [--spend-col "Cost"] [--baseline 2026-10-01:2026-10-28 --recent 2026-10-29:2026-11-11] \
      [--decimal-comma] [--source tiktok_ads]
Without --baseline and --recent the default periods are recorded (export the CSVs for exactly those).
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

SKILL = "mkt-04-ad-rotation"


def read_period(path: str, cols: dict[str, str | None], decimal: str | None = None) -> dict[str, dict]:
    out: dict[str, dict] = {}
    needed = [c for c in (cols["id"], cols["impressions"], cols["clicks"], cols["conversions"]) if c]
    for n, row in enumerate(mc.read_csv_rows(path, header_has=needed), 1):
        aid = mc.csv_column(row, cols["id"] or "", "ad ID")
        if not aid:
            continue  # total and blank lines that some exports add
        agg = out.setdefault(aid, {"name": "", "impressions": 0.0, "clicks": 0.0, "conversions": 0.0, "spend": 0.0})
        if cols["name"]:
            agg["name"] = agg["name"] or mc.csv_column(row, cols["name"], "ad name")
        for key in ("impressions", "clicks", "conversions"):
            agg[key] += mc.parse_number(mc.csv_column(row, cols[key] or "", key), f"{path} row {n} {key}", decimal)
        if cols["spend"]:
            agg["spend"] += mc.parse_number(mc.csv_column(row, cols["spend"], "spend"), f"{path} row {n} spend", decimal)
    for aid, a in out.items():
        imp, clk, conv = int(a["impressions"]), int(a["clicks"]), int(a["conversions"])
        if clk > imp:
            raise mc.MktError(f"Ad {aid} in {path}: expected impressions >= clicks ({imp}, {clk})")
        a.update(impressions=imp, clicks=clk, conversions=conv, spend=round(a["spend"], 2) if cols["spend"] else None)
    if not out:
        raise mc.MktError(f"{path} has no rows with an ad ID")
    return out


def build(baseline_csv: str, recent_csv: str, cols: dict[str, str | None], baseline: str, recent: str, source: str, decimal: str | None = None) -> dict:
    b0, b1 = mc.parse_range(baseline)
    r0, r1 = mc.parse_range(recent)
    base = read_period(baseline_csv, cols, decimal)
    rec = read_period(recent_csv, cols, decimal)
    ads = [
        {
            "ad_id": aid,
            "name": r["name"] or base[aid]["name"],
            "status": "",
            "baseline": {k: base[aid][k] for k in ("impressions", "clicks", "conversions", "spend")},
            "recent": {k: r[k] for k in ("impressions", "clicks", "conversions", "spend")},
        }
        for aid, r in rec.items()
        if aid in base
    ]
    if not ads:
        raise mc.MktError("No ad appears in both CSV files; check that --id-col holds the same IDs in both")
    return {"baseline_label": f"{b0}..{b1}", "recent_label": f"{r0}..{r1}", "source": source, "ads": ads}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--show-periods", action="store_true", help="Print the two periods to export and stop")
    ap.add_argument("--baseline-csv")
    ap.add_argument("--recent-csv")
    ap.add_argument("--id-col")
    ap.add_argument("--impressions-col")
    ap.add_argument("--clicks-col")
    ap.add_argument("--conversions-col")
    ap.add_argument("--name-col")
    ap.add_argument("--spend-col")
    ap.add_argument("--baseline", help="YYYY-MM-DD:YYYY-MM-DD of the baseline export (default: the rule's period)")
    ap.add_argument("--recent", help="YYYY-MM-DD:YYYY-MM-DD of the recent export (default: the rule's period)")
    ap.add_argument("--decimal-comma", action="store_true", help="The export writes decimals with a comma")
    ap.add_argument("--source", default="csv", help="Where the reports came from, e.g. tiktok_ads")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        baseline, recent = mc.ad_periods(args.baseline, args.recent)
        if args.show_periods:
            print(f"Baseline: {baseline.replace(':', ' to ')}")
            print(f"Recent:   {recent.replace(':', ' to ')}")
            return
        required = {"--baseline-csv": args.baseline_csv, "--recent-csv": args.recent_csv, "--id-col": args.id_col,
                    "--impressions-col": args.impressions_col, "--clicks-col": args.clicks_col, "--conversions-col": args.conversions_col}
        missing = [k for k, v in required.items() if not v]
        if missing:
            raise mc.MktError(f"Missing: {', '.join(missing)}")
        cols = {
            "id": args.id_col,
            "name": args.name_col,
            "impressions": args.impressions_col,
            "clicks": args.clicks_col,
            "conversions": args.conversions_col,
            "spend": args.spend_col,
        }
        data = build(args.baseline_csv, args.recent_csv, cols, baseline, recent, args.source, "," if args.decimal_comma else None)
        path = mc.save_run(pdir, SKILL, "ads", data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(data['ads'])} ads with both periods: {path}")


if __name__ == "__main__":
    main()
