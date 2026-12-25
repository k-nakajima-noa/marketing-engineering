"""List the pages of your own site from its sitemap, to choose internal links for an article.

Reads the sitemap from --sitemap, or the Sitemap: lines of robots.txt, or <site_url>/sitemap.xml
(in that order). Sitemap index files are followed (up to --max-sitemaps sitemaps). Only sitemaps
and pages on the site's own host (site_url's host or its subdomains) are used, and documents that
declare a DOCTYPE or entities are refused (the XML risks in Python's documentation). With
--titles N, the titles of the first N pages are fetched too (one request per page, at a
person's pace).

Output: data/mkt-07-seo-articles/<date>/site_pages.json: [{"url", "lastmod", "title"}]

Usage: python3 sitemap_pages.py --data-repo PATH --product SLUG [--sitemap URL] [--titles 0] [--max-sitemaps 20]
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-07-seo-articles"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def _own(url: str, host: str) -> bool:
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    return bool(host) and (h == host or h.endswith("." + host))


def _locs(xml_text: str) -> tuple[str, list[dict]]:
    """("index" | "urlset", entries) of a sitemap document."""
    if re.search(r"<!(DOCTYPE|ENTITY)", xml_text, re.I):
        raise mc.MktError("the sitemap declares a DOCTYPE or entities, which is refused")
    try:
        root = ET.fromstring(xml_text.encode("utf-8"))
    except ET.ParseError as e:
        raise mc.MktError(f"not a valid sitemap ({e})") from e
    kind = "index" if root.tag.endswith("sitemapindex") else "urlset"
    child = "sitemap" if kind == "index" else "url"
    entries = []
    for el in root.iter(f"{NS}{child}"):
        loc = (el.findtext(f"{NS}loc") or "").strip()
        if loc:
            entries.append({"url": loc, "lastmod": (el.findtext(f"{NS}lastmod") or "").strip()})
    return kind, entries


def sitemap_urls(site_url: str, sitemap: str | None, opener=None) -> list[str]:
    if sitemap:
        return [sitemap]
    base = site_url.rstrip("/")
    try:
        robots = mc.fetch_page(base + "/robots.txt", opener)["html"]
        found = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots)
        if found:
            return found
    except mc.MktError:
        pass  # no robots.txt: fall back to the conventional place
    return [base + "/sitemap.xml"]


def collect(site_url: str, sitemap: str | None, max_sitemaps: int, opener=None) -> tuple[list[dict], list[str]]:
    host = (urllib.parse.urlsplit(site_url or sitemap or "").hostname or "").lower().removeprefix("www.")
    queue = sitemap_urls(site_url, sitemap, opener)
    seen: set[str] = set()
    pages: dict[str, dict] = {}
    problems: list[str] = []
    while queue and len(seen) < max_sitemaps:
        sm = queue.pop(0)
        if sm in seen:
            continue
        if not _own(sm, host):
            problems.append(f"{sm}: not on {host}, not read")
            continue
        seen.add(sm)
        try:
            kind, entries = _locs(mc.fetch_page(sm, opener)["html"])
        except mc.MktError as e:
            problems.append(f"{sm}: {e}")
            continue
        if kind == "index":
            queue += [e["url"] for e in entries]
        else:
            for e in entries:
                if _own(e["url"], host):
                    pages.setdefault(e["url"], {**e, "title": ""})
    if queue:
        problems.append(f"{len(queue)} more sitemaps not read (--max-sitemaps {max_sitemaps})")
    if not pages and problems:
        raise mc.MktError("No pages found: " + "; ".join(problems))
    return list(pages.values()), problems


def add_titles(pages: list[dict], n: int, opener=None) -> None:
    for p in pages[:n]:
        try:
            p["title"] = mc.parse_page(mc.fetch_page(p["url"], opener)["html"])["title"]
        except mc.MktError as e:
            p["title_error"] = str(e)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--sitemap", help="Sitemap URL (default: from robots.txt, else <site_url>/sitemap.xml)")
    ap.add_argument("--titles", type=int, default=0, help="Fetch the titles of the first N pages")
    ap.add_argument("--max-sitemaps", type=int, default=20)
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        site = mc.load_config(pdir).get("site_url")
        if not site and not args.sitemap:
            raise mc.MktError("Set site_url in config.json or pass --sitemap")
        if args.titles < 0 or not 1 <= args.max_sitemaps <= 500:
            raise mc.MktError("--titles must not be negative and --max-sitemaps must be between 1 and 500")
        pages, problems = collect(site or "", args.sitemap, args.max_sitemaps)
        add_titles(pages, args.titles)
        path = mc.save_run(pdir, SKILL, "site_pages", pages)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"{len(pages)} pages: {path}")
    for p in problems:
        print(f"- not read: {p}")


if __name__ == "__main__":
    main()
