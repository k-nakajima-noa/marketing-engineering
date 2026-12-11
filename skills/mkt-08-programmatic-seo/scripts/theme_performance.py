"""Search Console results per theme of published programmatic pages.

--pages: [{"url": "https://example.com/crm-for-dentists", "theme": "industry", "published": "2026-10-01"}]
--gsc:   Search Console rows with the "page" dimension ({"period", "dimensions", "rows"}, the
         format of mkt-07's gsc_fetch.py), or
--fetch-period YYYY-MM-DD:YYYY-MM-DD to fetch them directly with gsc_property from config.json.

Per theme: pages published, pages with any impressions, total impressions and clicks, and
impressions per page. Pages with no rows in Search Console count as zero.

Output: data/mkt-08-programmatic-seo/<date>/theme_performance.json

Usage:
  python3 theme_performance.py --data-repo PATH --product SLUG --pages pages.json (--gsc rows.json | --fetch-period RANGE)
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

SKILL = "mkt-08-programmatic-seo"


def aggregate(pages: object, gsc: dict) -> dict:
    if not isinstance(pages, list) or not pages:
        raise mc.MktError("--pages has no pages")
    if "page" not in (gsc.get("dimensions") or []):
        raise mc.MktError("The Search Console data must include the page dimension")
    per_page: dict[str, dict] = {}
    for r in gsc.get("rows", []):
        u = r.get("page")
        if u:
            agg = per_page.setdefault(u, {"impressions": 0, "clicks": 0})
            agg["impressions"] += int(r.get("impressions", 0))
            agg["clicks"] += int(r.get("clicks", 0))
    themes: dict[str, dict] = {}
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or not p.get("url") or not p.get("theme"):
            raise mc.MktError(f"Page {i} needs url and theme")
        t = themes.setdefault(p["theme"], {"theme": p["theme"], "pages": 0, "pages_with_impressions": 0, "impressions": 0, "clicks": 0})
        stats = per_page.get(p["url"], {"impressions": 0, "clicks": 0})
        t["pages"] += 1
        t["pages_with_impressions"] += 1 if stats["impressions"] else 0
        t["impressions"] += stats["impressions"]
        t["clicks"] += stats["clicks"]
    out = []
    for t in themes.values():
        t["impressions_per_page"] = t["impressions"] / t["pages"]
        t["share_with_impressions"] = t["pages_with_impressions"] / t["pages"]
        out.append(t)
    out.sort(key=lambda t: -t["impressions_per_page"])
    return {"period": gsc.get("period"), "themes": out}


def run(data_repo: str, product: str, pages_path: str, gsc_path: str | None, fetch_period: str | None, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    if bool(gsc_path) == bool(fetch_period):
        raise mc.MktError("Give exactly one of --gsc or --fetch-period")
    if gsc_path:
        gsc = mc.read_input(gsc_path)
    else:
        site = mc.load_config(pdir).get("gsc_property")
        if not site:
            raise mc.MktError("config.json gsc_property is not set")
        a, b = mc.parse_range(fetch_period or "")
        gsc = {"period": f"{a}..{b}", "dimensions": ["page"], "rows": mc.gsc_query(site, a, b, ["page"], http=http)}
    result = aggregate(mc.read_input(pages_path), gsc)
    mc.save_run(pdir, SKILL, "theme_performance", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"Period: {result['period']}"]
    for t in result["themes"]:
        lines.append(
            f"- {t['theme']}: {t['pages']} pages, {t['share_with_impressions']:.0%} with impressions, "
            f"{t['impressions_per_page']:.1f} impressions/page, {t['clicks']} clicks"
        )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--pages", required=True)
    ap.add_argument("--gsc")
    ap.add_argument("--fetch-period")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.pages, args.gsc, args.fetch_period)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
