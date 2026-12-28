"""Fetch every competitor page listed in config.json and save the visible text for snapshot_diff.py.

Reads competitors[].urls ({"pricing": "https://...", ...}). Each page is fetched once, at a
person's pace, only when the site's robots.txt allows it; scripts, styles and markup are
removed and the visible text is kept line by line (so the next run can be compared line by line).

Pages that cannot be fetched from here are listed with the reason, in two groups:
- refused by robots.txt (or robots.txt answered with a server error, which RFC 9309 treats as
  refusing the whole site): only text the user copies from the page in their own browser may be
  added, with "read_with": "user_copy".
- not reachable (an error, no visible text, or a network that does not reach the site): add the
  page's full text, copied by the user ("user_copy") or read with Claude's web fetch tool asking
  for the complete visible text word for word ("web_fetch").
  [{"competitor": "Acme", "page": "pricing", "read_with": "user_copy", "text": "full text"}]
--supplement adds to today's file without fetching again. snapshot_diff.py compares a page only
with a previous text read the same way, because a different way of reading gives different text.

Output: data/mkt-01-competitor-watch/<date>/fetched.json (snapshot_diff.py reads the latest one).

Usage:
  python3 fetch_pages.py --data-repo PATH --product SLUG [--only "Acme"]
  python3 fetch_pages.py --data-repo PATH --product SLUG --supplement webfetch.json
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

SKILL = "mkt-01-competitor-watch"


def targets(config: dict, only: str | None) -> list[dict]:
    comps = config.get("competitors") or []
    out = []
    for c in comps:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        if only and c["name"] != only:
            continue
        for page, url in (c.get("urls") or {}).items():
            out.append({"competitor": c["name"], "page": page, "url": url})
    if not out:
        raise mc.MktError("No competitor pages to fetch: set competitors[].urls in config.json" + (f" for {only}" if only else ""))
    return out


def fetch_all(items: list[dict], opener=None) -> list[dict]:
    rows = []
    for t in items:
        try:
            page = mc.fetch_page(t["url"], opener)
            text = mc.parse_page(page["html"])["text"]
            error = None if text.strip() else "the page has no visible text (it may need JavaScript)"
            rows.append({**t, "text": text, "error": error, "robots_refused": False, "read_with": "script"})
        except mc.RobotsDisallowed as e:
            rows.append({**t, "text": "", "error": str(e), "robots_refused": True, "read_with": None})
        except mc.MktError as e:
            rows.append({**t, "text": "", "error": str(e), "robots_refused": False, "read_with": None})
    return rows


def _today_file(pdir: Path) -> Path:
    return pdir / "data" / SKILL / mc.today_str() / "fetched.json"


def supplement(pdir: Path, items: object) -> list[dict]:
    """Put texts read with web fetch into today's file (replacing a failed or missing page)."""
    path = _today_file(pdir)
    if not path.is_file():
        raise mc.MktError("Run fetch_pages.py without --supplement first today")
    if not isinstance(items, list) or not items:
        raise mc.MktError("--supplement must be a list of pages")
    rows = mc.load_run(path)
    by_key = {(r["competitor"], r["page"]): r for r in rows}
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not it.get("competitor") or not it.get("page") or not (it.get("text") or "").strip():
            raise mc.MktError(f"Supplement item {i} needs competitor, page and the full text")
        if it.get("read_with") not in ("user_copy", "web_fetch"):
            raise mc.MktError(f"Supplement item {i}: read_with must be user_copy or web_fetch")
        key = (it["competitor"], it["page"])
        if key not in by_key:
            raise mc.MktError(f"{key[0]} / {key[1]} is not one of today's pages (check the names in config.json)")
        row = by_key[key]
        if not row.get("error"):
            raise mc.MktError(f"{key[0]} / {key[1]} was fetched today; only pages that failed can be added")
        if row.get("robots_refused") and it["read_with"] != "user_copy":
            raise mc.MktError(f"{key[0]} / {key[1]} is refused by robots.txt; only text the user copied (read_with user_copy) is accepted")
        row.update(text=it["text"], error=None, read_with=it["read_with"])
    mc.save_run(pdir, SKILL, "fetched", rows)
    return rows


def summarize(rows: list[dict]) -> str:
    failed = [r for r in rows if r["error"]]
    lines = [f"{len(rows) - len(failed)} of {len(rows)} pages have text"]
    refused = [r for r in failed if r.get("robots_refused")]
    other = [r for r in failed if not r.get("robots_refused")]
    if refused:
        lines.append("Refused by robots.txt (add only text the user copies, read_with user_copy):")
        lines += [f"- {r['competitor']} / {r['page']}: {r['url']} ({r['error']})" for r in refused]
    if other:
        lines.append("Not reachable from here (add the full text, read_with user_copy or web_fetch):")
        lines += [f"- {r['competitor']} / {r['page']}: {r['url']} ({r['error']})" for r in other]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--only", help="Fetch only this competitor (its name in config.json)")
    ap.add_argument("--supplement", help="Pages that failed, read by the user or with web fetch, to add to today's file")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if args.supplement:
            rows = supplement(pdir, mc.read_input(args.supplement))
        else:
            fresh = fetch_all(targets(mc.load_config(pdir), args.only))
            # a second run on the same day (for example with --only) replaces its pages and keeps the others
            earlier = mc.load_run(_today_file(pdir)) if _today_file(pdir).is_file() else []
            merged = {(r["competitor"], r["page"]): r for r in earlier}
            merged.update({(r["competitor"], r["page"]): r for r in fresh})
            rows = list(merged.values())
            mc.save_run(pdir, SKILL, "fetched", rows)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(summarize(rows))
    print(f"Saved: {_today_file(pdir)}")


if __name__ == "__main__":
    main()
