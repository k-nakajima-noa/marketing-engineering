"""Read the pages that rank for each keyword and save their titles and headings for keyword_plan.py.

Input (--input): the result URLs Claude found with web search, in ranking order:
  [{"keyword": "crm 比較", "urls": ["https://a.example/x", "https://b.example/y", ...]}]

Each page is fetched once (a URL shared by several keywords is read once), at a person's pace,
only when its robots.txt allows it, and its <title> and h1-h3 headings are extracted.

Pages that cannot be read from here are listed with the reason, in two groups:
- refused by robots.txt (or robots.txt answered with a server error, treated as refusing the
  site by RFC 9309): add only what the user copies from the page ("read_with": "user_copy").
- not reachable: add what the user copies, or what Claude's web fetch tool returns when asked for
  the page title and its h1-h3 headings word for word ("read_with": "web_fetch").
--supplement adds them to today's file without fetching again:
  [{"url": "https://a.example/x", "read_with": "user_copy", "title": "...", "headings": ["H2 ...", "H3 ..."]}]

Output: data/mkt-07-seo-articles/<date>/serp.json in the keyword_plan.py --serp format
(keyword_plan.py reads it with --serp latest).

Usage:
  python3 serp_pages.py --data-repo PATH --product SLUG --input urls.json [--top 10]
  python3 serp_pages.py --data-repo PATH --product SLUG --supplement webfetch.json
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

SKILL = "mkt-07-seo-articles"


def validate(items: object, top: int) -> list[dict]:
    if not isinstance(items, list) or not items:
        raise mc.MktError("The input must be a list of keywords with their result URLs")
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not (it.get("keyword") or "").strip() or not isinstance(it.get("urls"), list):
            raise mc.MktError(f"Item {i} needs keyword and urls")
        urls = [u for u in it["urls"] if isinstance(u, str)]
        bad = [u for u in urls if not mc.is_url(u)]
        if bad:
            raise mc.MktError(f"Item {i} has URLs that are not http(s): {bad[:3]}")
        out.append({"keyword": it["keyword"].strip(), "urls": list(dict.fromkeys(urls))[:top]})
    return out


def collect(keywords: list[dict], opener=None) -> list[dict]:
    pages: dict[str, dict] = {}
    for k in keywords:
        for u in k["urls"]:
            if u in pages:
                continue
            try:
                parsed = mc.parse_page(mc.fetch_page(u, opener)["html"])
                pages[u] = {"url": u, "title": parsed["title"], "headings": parsed["headings"], "error": None, "robots_refused": False, "read_with": "script"}
            except mc.RobotsDisallowed as e:
                pages[u] = {"url": u, "title": "", "headings": [], "error": str(e), "robots_refused": True, "read_with": None}
            except mc.MktError as e:
                pages[u] = {"url": u, "title": "", "headings": [], "error": str(e), "robots_refused": False, "read_with": None}
    return [{"keyword": k["keyword"], "results": [pages[u] for u in k["urls"]]} for k in keywords]


def _today_file(pdir: Path) -> Path:
    return pdir / "data" / SKILL / mc.today_str() / "serp.json"


def supplement(pdir: Path, items: object) -> list[dict]:
    path = _today_file(pdir)
    if not path.is_file():
        raise mc.MktError("Run serp_pages.py with --input first today")
    if not isinstance(items, list) or not items:
        raise mc.MktError("--supplement must be a list of pages")
    data = mc.load_run(path)
    by_url = {r["url"]: r for k in data for r in k["results"]}
    for i, it in enumerate(items):
        if not isinstance(it, dict) or it.get("url") not in by_url:
            raise mc.MktError(f"Supplement item {i}: url must be one of today's result URLs")
        headings = it.get("headings", [])
        if not isinstance(headings, list) or not all(isinstance(h, str) for h in headings) or not (it.get("title") or headings):
            raise mc.MktError(f"Supplement item {i} needs the title and/or the headings (a list of texts)")
        if it.get("read_with") not in ("user_copy", "web_fetch"):
            raise mc.MktError(f"Supplement item {i}: read_with must be user_copy or web_fetch")
        row = by_url[it["url"]]
        if not row.get("error"):
            raise mc.MktError(f"Supplement item {i}: {it['url']} was read today; only pages that failed can be added")
        if row.get("robots_refused") and it["read_with"] != "user_copy":
            raise mc.MktError(f"Supplement item {i}: {it['url']} is refused by robots.txt; only what the user copied (read_with user_copy) is accepted")
    for it in items:
        for k in data:
            for r in k["results"]:
                if r["url"] == it["url"]:
                    r.update(title=it.get("title", ""), headings=list(it.get("headings") or []), error=None, read_with=it["read_with"])
    mc.save_run(pdir, SKILL, "serp", data)
    return data


def summarize(data: list[dict]) -> str:
    results = {r["url"]: r for k in data for r in k["results"]}
    failed = [r for r in results.values() if r["error"]]
    lines = [f"{len(data)} keywords, {len(results) - len(failed)} of {len(results)} pages read"]
    refused = [r for r in failed if r.get("robots_refused")]
    other = [r for r in failed if not r.get("robots_refused")]
    if refused:
        lines.append("Refused by robots.txt (add only what the user copies, read_with user_copy):")
        lines += [f"- {r['url']} ({r['error']})" for r in refused]
    if other:
        lines.append("Not reachable from here (add with read_with user_copy or web_fetch):")
        lines += [f"- {r['url']} ({r['error']})" for r in other]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", help="Keywords and their result URLs")
    group.add_argument("--supplement", help="Pages that failed, read by the user or with web fetch, to add to today's file")
    ap.add_argument("--top", type=int, default=10, help="Results to read per keyword (default 10, the first results page)")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if args.supplement:
            data = supplement(pdir, mc.read_input(args.supplement))
        else:
            if not 1 <= args.top <= 30:
                raise mc.MktError("--top must be between 1 and 30")
            data = collect(validate(mc.read_input(args.input), args.top))
            mc.save_run(pdir, SKILL, "serp", data)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(summarize(data))
    print(f"Saved: {_today_file(pdir)}")


if __name__ == "__main__":
    main()
