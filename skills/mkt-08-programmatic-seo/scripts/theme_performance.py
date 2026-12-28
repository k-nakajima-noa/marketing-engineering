"""Search Console results per theme of published programmatic pages.

Pages (one of):
--base-url URL: the pages generate_pages.py made (every saved manifest), published at
         <URL>/<slug>. Each URL is checked once: pages that return 404 or 410 are not live and
         are left out (listed in the output); pages that cannot be checked from here are kept
         and marked "unchecked".
--pages FILE: [{"url": "https://example.com/crm-for-dentists", "theme": "industry", "published": "2026-10-01"}]

Search Console rows (one of; default: fetch the last 28 days that have data):
--gsc FILE: rows with the "page" dimension ({"period", "dimensions", "rows"}, the format of
         mkt-07's gsc_fetch.py)
--fetch-period YYYY-MM-DD:YYYY-MM-DD to fetch them with gsc_property from config.json.

URLs are compared after normalising (lowercase host, no trailing slash, no fragment), so
"https://Example.com/a/" and "https://example.com/a" are the same page.

Per theme: pages published, pages with any impressions, total impressions and clicks, and
impressions per page. Pages with no rows in Search Console count as zero.

Output: data/mkt-08-programmatic-seo/<date>/theme_performance.json

Usage:
  python3 theme_performance.py --data-repo PATH --product SLUG (--base-url https://example.com/tools | --pages pages.json) \
      [--gsc rows.json | --fetch-period RANGE] [--min-age 28] [--no-check]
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

SKILL = "mkt-08-programmatic-seo"


def aggregate(pages: object, gsc: dict) -> dict:
    if not isinstance(pages, list) or not pages:
        raise mc.MktError("--pages has no pages")
    if "page" not in (gsc.get("dimensions") or []):
        raise mc.MktError("The Search Console data must include the page dimension")
    per_page: dict[str, dict] = {}
    for r in gsc.get("rows", []):
        u = mc.normalize_url(r["page"]) if r.get("page") else ""
        if u:
            agg = per_page.setdefault(u, {"impressions": 0, "clicks": 0})
            agg["impressions"] += int(r.get("impressions", 0))
            agg["clicks"] += int(r.get("clicks", 0))
    themes: dict[str, dict] = {}
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or not p.get("url") or not p.get("theme"):
            raise mc.MktError(f"Page {i} needs url and theme")
        t = themes.setdefault(p["theme"], {"theme": p["theme"], "pages": 0, "pages_with_impressions": 0, "impressions": 0, "clicks": 0})
        stats = per_page.get(mc.normalize_url(p["url"]), {"impressions": 0, "clicks": 0})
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


def published_dates(pdir: Path) -> dict[str, str]:
    """slug -> the first date it was recorded as published."""
    out: dict[str, str] = {}
    for e in mc.read_history(pdir, SKILL):
        if e.get("type") != "published":
            continue
        date = mc.parse_date(e.get("date"), "published date").isoformat()
        for slug in str(e.get("slugs") or "").split(","):
            slug = slug.strip()
            if slug and (slug not in out or date < out[slug]):
                out[slug] = date
    return out


def manifest_pages(pdir: Path, base_url: str, check: bool, opener=None) -> tuple[list[dict], list[dict], list[str]]:
    """Generated pages that were recorded as published, at <base_url>/<slug>.
    Returns (pages to measure, pages left out because they are not live, slugs not published)."""
    if not mc.is_url(base_url):
        raise mc.MktError("--base-url must be an http(s) URL")
    generated: dict[str, str] = {}
    for path in mc.list_runs(pdir, SKILL, "manifest"):
        for p in mc.load_run(path).get("pages", []):
            generated.setdefault(p["slug"], p["theme"])
    if not generated:
        raise mc.MktError("No pages generated yet (run generate_pages.py first)")
    published = published_dates(pdir)
    found = {s: {"url": f"{base_url.rstrip('/')}/{s}", "theme": th, "published": published[s]} for s, th in generated.items() if s in published}
    not_published = sorted(s for s in generated if s not in published)
    pages, not_live = [], []
    for p in found.values():
        if not check:
            pages.append(p)
            continue
        st = mc.url_status(p["url"], opener)
        if st.get("status") in (404, 410):
            not_live.append({**p, "status": st["status"]})
        else:
            pages.append({**p, **({"unchecked": st["error"]} if "error" in st else {})})
    return pages, not_live, not_published


def run(
    data_repo: str,
    product: str,
    pages_path: str | None,
    gsc_path: str | None,
    fetch_period: str | None,
    base_url: str | None = None,
    check: bool = True,
    min_age: int = 28,
    http=mc.http_json,
    opener=None,
) -> dict:
    pdir = mc.require_product(data_repo, product)
    if bool(pages_path) == bool(base_url):
        raise mc.MktError("Give exactly one of --pages or --base-url")
    if gsc_path and fetch_period:
        raise mc.MktError("Give --gsc or --fetch-period, not both")
    if gsc_path:
        gsc = mc.unwrap_run(mc.read_input(gsc_path))
    else:
        site = mc.load_config(pdir).get("gsc_property")
        if not site:
            raise mc.MktError("config.json gsc_property is not set")
        a, b = mc.parse_range(fetch_period or mc.range_ending(mc.gsc_last_data_date(site, http=http), 28))
        gsc = {"period": f"{a}..{b}", "dimensions": ["page"], "rows": mc.gsc_query(site, a, b, ["page"], http=http)}
    if min_age < 0:
        raise mc.MktError("--min-age must not be negative")
    not_live: list[dict] = []
    not_published: list[str] = []
    if base_url:
        pages, not_live, not_published = manifest_pages(pdir, base_url, check, opener)
    else:
        pages = mc.read_input(pages_path or "")
        if not isinstance(pages, list):
            raise mc.MktError("--pages must be a list of pages")
    period_end = mc.parse_range(str(gsc.get("period", "")).replace("..", ":"))[1]
    cutoff = (mc.parse_date(period_end, "period end") - dt.timedelta(days=min_age)).isoformat()
    too_new = [p for p in pages if isinstance(p, dict) and p.get("published") and mc.parse_date(p["published"], "published").isoformat() > cutoff]
    pages = [p for p in pages if p not in too_new]
    if not pages:
        raise mc.MktError(
            f"No page can be measured yet: {len(too_new)} too new (published after {cutoff}), {len(not_live)} not live, "
            f"{len(not_published)} not recorded as published"
        )
    result = aggregate(pages, gsc)
    result["not_live"] = not_live
    result["too_new"] = [{"url": p["url"], "published": p["published"]} for p in too_new]
    result["not_published"] = not_published
    result["min_age"] = min_age
    result["unchecked"] = [p["url"] for p in (pages if base_url else []) if "unchecked" in p]
    mc.save_run(pdir, SKILL, "theme_performance", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"Period: {result['period']}"]
    for t in result["themes"]:
        lines.append(
            f"- {t['theme']}: {t['pages']} pages, {t['share_with_impressions']:.0%} with impressions, "
            f"{t['impressions_per_page']:.1f} impressions/page, {t['clicks']} clicks"
        )
    for p in result.get("not_live", []):
        lines.append(f"- not live (HTTP {p['status']}), left out: {p['url']}")
    if result.get("too_new"):
        lines.append(f"- published less than {result['min_age']} days before the period ended, left out: {len(result['too_new'])} pages")
    if result.get("not_published"):
        lines.append(f"- generated but not recorded as published: {len(result['not_published'])} pages")
    if result.get("unchecked"):
        lines.append(f"- could not check from here, counted anyway: {len(result['unchecked'])} pages")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--pages")
    ap.add_argument("--base-url", help="Where the generated pages are published: <URL>/<slug>")
    ap.add_argument("--no-check", action="store_true", help="With --base-url: do not check that each page is live")
    ap.add_argument("--gsc")
    ap.add_argument("--fetch-period")
    ap.add_argument("--min-age", type=int, default=28, help="Days a page must have been published before the period ends")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.pages, args.gsc, args.fetch_period, args.base_url, not args.no_check, args.min_age)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
