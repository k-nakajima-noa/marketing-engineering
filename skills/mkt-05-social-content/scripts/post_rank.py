"""Rank posts by engagement and aggregate by the tags you assigned (format, hook, topic...).

Input (--input, one or more): files of posts, or "latest:<name>" for a file saved by
fetch_youtube.py, fetch_instagram.py or import_posts_csv.py. All are combined; a post that
appears twice (same platform and post_id) is counted once.
  [{"platform": "instagram", "account": "@someone", "post_id": "1", "url": "...", "text": "...",
    "posted_at": "2026-11-02", "followers": 12000,
    "metrics": {"views": 50000, "likes": 2100, "comments": 80, "shares": 300, "saves": 900},
    "tags": ["format:carousel", "hook:question", "topic:pricing"]}]
  Missing metrics count as 0.

Tags (--tags): the tags Claude assigned (the judgement part), as {"<post_id>": ["format:...", ...]}.
They are added to the tags already on each post; this script only counts.

Engagement rate = (likes + comments + shares + saves) / views, or / followers when views are
unknown. Saves and shares are also reported per view, because they signal intent better than likes.

Output: data/mkt-05-social-content/<date>/<name>.json (name: --name, default "ranking")

--min-views skips posts with fewer views (posts without view counts use followers instead).
Posts with neither views nor followers are skipped.

Usage: python3 post_rank.py --data-repo PATH --product SLUG --input latest:genre_youtube posts.json [--tags tags.json] \
           [--name ranking] [--min-views 0]
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-05-social-content"
METRICS = ("views", "likes", "comments", "shares", "saves")


def _num(v: object, label: str) -> int:
    if v is None:
        return 0
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise mc.MktError(f"{label} must be a non-negative number")
    return int(v)


def score(posts: object, min_views: int = 0) -> dict:
    if not isinstance(posts, list) or not posts:
        raise mc.MktError("There are no posts in the input")
    rows = []
    skipped = 0
    for i, p in enumerate(posts):
        if not isinstance(p, dict) or not p.get("post_id"):
            raise mc.MktError(f"Post {i} has no post_id")
        m = {k: _num((p.get("metrics") or {}).get(k), f"post {p['post_id']} {k}") for k in METRICS}
        followers = _num(p.get("followers"), f"post {p['post_id']} followers")
        if (m["views"] and m["views"] < min_views) or (not m["views"] and not followers):
            skipped += 1  # too few views, or no basis to compute a rate
            continue
        denom, basis = (m["views"], "views") if m["views"] else (followers, "followers")
        interactions = m["likes"] + m["comments"] + m["shares"] + m["saves"]
        rows.append(
            {
                "platform": p.get("platform", ""),
                "account": p.get("account", ""),
                "post_id": str(p["post_id"]),
                "url": p.get("url", ""),
                "text": p.get("text", ""),
                "posted_at": p.get("posted_at", ""),
                "tags": list(p.get("tags") or []),
                "metrics": m,
                "engagement_rate": interactions / denom if denom else None,
                "rate_basis": basis if denom else None,
                "save_share_per_view": (m["saves"] + m["shares"]) / m["views"] if m["views"] else None,
            }
        )
    rows.sort(key=lambda r: (r["engagement_rate"] is None, -(r["engagement_rate"] or 0)))
    by_tag: dict[str, list[dict]] = {}
    for r in rows:
        for t in r["tags"]:
            by_tag.setdefault(t, []).append(r)
    tags: list[dict[str, Any]] = []
    for t, rs in by_tag.items():
        rates = [r["engagement_rate"] for r in rs if r["engagement_rate"] is not None]
        ss = [r["save_share_per_view"] for r in rs if r["save_share_per_view"] is not None]
        tags.append(
            {
                "tag": t,
                "posts": len(rs),
                "median_engagement_rate": statistics.median(rates) if rates else None,
                "median_save_share_per_view": statistics.median(ss) if ss else None,
            }
        )
    tags.sort(key=lambda x: (x["median_engagement_rate"] is None, -(x["median_engagement_rate"] or 0), -x["posts"]))
    overall = [r["engagement_rate"] for r in rows if r["engagement_rate"] is not None]
    return {
        "posts": rows,
        "tags": tags,
        "median_engagement_rate": statistics.median(overall) if overall else None,
        "skipped_low_views": skipped,
    }


def combine(sources: list[object], tags: object | None) -> list[dict]:
    """One list of posts with Claude's tags added. Each post is kept once (platform + post_id)."""
    if tags is not None and not (isinstance(tags, dict) and all(isinstance(v, list) and all(isinstance(t, str) for t in v) for v in tags.values())):
        raise mc.MktError('--tags must be an object like {"<post_id>": ["format:carousel", "hook:question"]}')
    posts: list[dict] = []
    seen: set[tuple] = set()
    for i, items in enumerate(sources):
        if not isinstance(items, list):
            raise mc.MktError(f"Input {i + 1} is not a list of posts")
        for p in items:
            if not isinstance(p, dict) or not p.get("post_id"):
                raise mc.MktError(f"Input {i + 1} has a post without post_id")
            key = (p.get("platform", ""), str(p["post_id"]))
            if key in seen:
                continue
            seen.add(key)
            extra = (tags or {}).get(str(p["post_id"]), [])
            posts.append({**p, "tags": list(dict.fromkeys([*(p.get("tags") or []), *extra]))})
    if tags:
        unknown = set(tags) - {k[1] for k in seen}
        if unknown:
            raise mc.MktError(f"--tags has post IDs that are not in the input: {', '.join(sorted(unknown)[:10])}")
    return posts


def run(data_repo: str, product: str, inputs: list[str], name: str, min_views: int, tags_path: str | None = None) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not inputs:
        raise mc.MktError("Give at least one --input")
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise mc.MktError("--name may contain lowercase letters, digits, _ and -")
    if "latest" in inputs:
        raise mc.MktError("Name the saved file to read: --input latest:<name> (e.g. latest:genre_youtube)")
    sources = [mc.resolve_input(v, pdir, SKILL, "")[1] for v in inputs]
    tags = mc.read_input(tags_path) if tags_path else None
    result = score(combine(sources, tags), min_views)
    mc.save_run(pdir, SKILL, name, result)
    return result


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.2f}%"


def summarize(result: dict) -> str:
    lines = [f"Median engagement rate: {_pct(result['median_engagement_rate'])} ({len(result['posts'])} posts)"]
    lines.append("Top posts:")
    for r in result["posts"][:10]:
        lines.append(f"- {_pct(r['engagement_rate'])} ({r['rate_basis']}) {r['account']} {r['url'] or r['post_id']}: {r['text'][:50]}")
    lines.append("Tags (median engagement, posts):")
    for t in result["tags"][:15]:
        lines.append(f"- {t['tag']}: {_pct(t['median_engagement_rate'])}, {t['posts']}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", nargs="+", required=True, help="Post files and/or latest:<name>")
    ap.add_argument("--tags", help="Tags assigned by Claude: {\"<post_id>\": [tags]}")
    ap.add_argument("--name", default="ranking")
    ap.add_argument("--min-views", type=int, default=0)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.name, args.min_views, args.tags)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
