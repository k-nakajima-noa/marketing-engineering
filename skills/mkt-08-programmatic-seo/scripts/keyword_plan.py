"""Turn search data into article candidates.

Two inputs, both optional but at least one needed:

--gsc: gsc_fetch.py output with dimensions query,page ("latest" reads the latest one it saved).
       Finds queries you already appear for but rank 4-20 (page one or two, not yet top three)
       with at least --min-impressions. Impressions, clicks and position per query come from its
       query-only rows (grouped by page, one search showing two of your pages counts twice); the
       pages per query come from the query,page rows. A file without query-only rows is refused.
--serp: what ranks for each keyword ("latest" reads the latest file saved by serp_pages.py):
        [{"keyword": "...", "results": [{"url": "...", "title": "...", "headings": ["H2 ...", ...]}]}]
        Keywords whose top results share at least --overlap URLs are grouped as one search
        intent (one article should cover them). Headings are counted per group so the outline
        can cover what ranking pages cover, and so the gaps are visible.

Output: data/mkt-07-seo-articles/<date>/keyword_plan.json

Usage: python3 keyword_plan.py --data-repo PATH --product SLUG [--gsc latest|rows.json] [--serp latest|serp.json] \
           [--min-impressions 50] [--overlap 3]
"""

from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-07-seo-articles"


def gsc_opportunities(data: dict, min_impressions: int) -> list[dict]:
    rows = data.get("rows") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise mc.MktError("The --gsc file has no rows")
    dims = data.get("dimensions") or []
    if "query" not in dims:
        raise mc.MktError("The --gsc file must include the query dimension")
    query_rows = rows if dims == ["query"] else data.get("query_rows")
    if not isinstance(query_rows, list):
        raise mc.MktError("The --gsc file has no query-only rows; fetch it again with gsc_fetch.py (it adds them)")
    pages_of: dict[str, set] = {}
    for r in rows:
        if r.get("query") and r.get("page"):
            pages_of.setdefault(r["query"], set()).add(r["page"])
    by_query: dict[str, dict] = {}
    for r in query_rows:
        q = r.get("query")
        if not q:
            continue
        imp = int(r.get("impressions", 0))
        by_query[q] = {"query": q, "clicks": int(r.get("clicks", 0)), "impressions": imp,
                       "weighted_pos": float(r.get("position", 0)) * imp, "pages": pages_of.get(q, set())}
    out = []
    for a in by_query.values():
        if a["impressions"] < min_impressions:
            continue
        pos = a["weighted_pos"] / a["impressions"] if a["impressions"] else None
        if pos is None or not (4 <= pos <= 20):
            continue
        out.append(
            {
                "query": a["query"],
                "impressions": a["impressions"],
                "clicks": a["clicks"],
                "avg_position": round(pos, 1),
                "pages": sorted(a["pages"]),
                "cannibalised": len(a["pages"]) > 1,
            }
        )
    out.sort(key=lambda x: -x["impressions"])
    return out


def serp_groups(data: object, overlap: int) -> list[dict]:
    if not isinstance(data, list):
        raise mc.MktError("The --serp file must be a list of keywords")
    kws = []
    for i, k in enumerate(data):
        if not isinstance(k, dict) or not k.get("keyword") or not isinstance(k.get("results"), list):
            raise mc.MktError(f"SERP item {i} needs keyword and results")
        kws.append(k)
    urls = [{r.get("url") for r in k["results"] if r.get("url")} for k in kws]
    # union-find over keywords that share enough ranking URLs
    parent = list(range(len(kws)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(kws)):
        for j in range(i + 1, len(kws)):
            if len(urls[i] & urls[j]) >= overlap:
                parent[find(i)] = find(j)
    members: dict[int, list[int]] = collections.defaultdict(list)
    for i in range(len(kws)):
        members[find(i)].append(i)
    groups: list[dict[str, Any]] = []
    for idx in members.values():
        heading_count: collections.Counter = collections.Counter()
        pages = 0
        for i in idx:
            for r in kws[i]["results"]:
                hs = {mc.normalize_text(h) for h in (r.get("headings") or []) if h and h.strip()}
                heading_count.update(hs)
                pages += 1
        groups.append(
            {
                "keywords": [kws[i]["keyword"] for i in idx],
                "pages_read": pages,
                "common_headings": [{"heading": h, "pages": n} for h, n in heading_count.most_common(30) if n >= 2],
                "top_urls": sorted(set().union(*(urls[i] for i in idx))),
            }
        )
    groups.sort(key=lambda g: -len(g["keywords"]))
    return groups


def run(data_repo: str, product: str, gsc: str | None, serp: str | None, min_impressions: int, overlap: int) -> dict:
    if not gsc and not serp:
        raise mc.MktError("Give --gsc, --serp or both")
    if overlap < 1:
        raise mc.MktError("--overlap must be at least 1")
    pdir = mc.require_product(data_repo, product)
    result = {
        "opportunities": gsc_opportunities(mc.resolve_input(gsc, pdir, SKILL, "gsc")[1], min_impressions) if gsc else [],
        "intent_groups": serp_groups(mc.resolve_input(serp, pdir, SKILL, "serp")[1], overlap) if serp else [],
        "min_impressions": min_impressions,
        "overlap": overlap,
    }
    mc.save_run(pdir, SKILL, "keyword_plan", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"Queries ranking 4-20 with enough impressions: {len(result['opportunities'])}"]
    for o in result["opportunities"][:15]:
        flag = " [several of your pages compete]" if o["cannibalised"] else ""
        lines.append(f"- {o['query']}: {o['impressions']} impressions, position {o['avg_position']}{flag}")
    lines.append(f"Search-intent groups: {len(result['intent_groups'])}")
    for g in result["intent_groups"][:10]:
        lines.append(f"- {', '.join(g['keywords'][:5])}: {len(g['common_headings'])} common headings")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--gsc")
    ap.add_argument("--serp")
    ap.add_argument("--min-impressions", type=int, default=50)
    ap.add_argument("--overlap", type=int, default=3)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.gsc, args.serp, args.min_impressions, args.overlap)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
