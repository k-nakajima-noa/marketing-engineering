"""Fetch your own Instagram professional account's recent posts and their insights (free API).

Output is the post_rank.py input format. Insight metric names change between API versions:
check the official "Instagram Media Insights" reference and pass them with --metrics.
The first metric that represents views (default name "views") fills metrics.views; "saved"
fills saves and "shares" fills shares.

Needs: an access token with insights permission for the account and the host allowed.
- graph.facebook.com (Instagram API with Facebook Login, default): the token is sent in the
  Authorization header. IG_ACCESS_TOKEN, else META_ACCESS_TOKEN, else a network secret for
  graph.facebook.com (one token can carry both the ads and the Instagram permissions).
- graph.instagram.com (Instagram API with Instagram Login, --host graph.instagram.com): the
  official reference shows the token only as the access_token query parameter, so this host
  needs IG_ACCESS_TOKEN as an environment variable; a network secret is not used.

Usage:
  python3 fetch_instagram.py --data-repo PATH --product SLUG --api-version v25.0 --ig-user-id 1784... \
      [--limit 30] [--metrics views,saved,shares,reach] [--host graph.facebook.com] [--name own_instagram]

Output: data/mkt-05-social-content/<date>/<name>.json (post_rank.py reads it with --input latest:<name>).
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-05-social-content"
HOSTS = {"graph.facebook.com", "graph.instagram.com"}
MAP = {"views": "views", "saved": "saves", "shares": "shares"}


def _auth(host: str) -> tuple[dict, dict]:
    """(headers, query parameters) that carry the token for the host."""
    if host == "graph.instagram.com":
        token = mc.env_token("IG_ACCESS_TOKEN")
        if not token:
            raise mc.MktError("graph.instagram.com needs IG_ACCESS_TOKEN set as an environment variable")
        return {}, {"access_token": token}
    token = mc.env_token("IG_ACCESS_TOKEN") or mc.env_token("META_ACCESS_TOKEN")
    return ({"Authorization": f"Bearer {token}"} if token else {}), {}


def fetch(
    api_version: str, ig_user_id: str, limit: int, metrics: list[str], host: str = "graph.facebook.com", http=mc.http_json
) -> list[dict]:
    if not re.fullmatch(r"v\d+\.\d+", api_version):
        raise mc.MktError("--api-version must look like v25.0")
    if not re.fullmatch(r"\d+", ig_user_id):
        raise mc.MktError("--ig-user-id is numeric")
    if host not in HOSTS:
        raise mc.MktError(f"--host must be one of {sorted(HOSTS)}")
    if not 1 <= limit <= 200:
        raise mc.MktError("--limit must be between 1 and 200")
    base = f"https://{host}/{api_version}"
    headers, auth = _auth(host)
    media: list[dict] = []
    url: str | None = f"{base}/{ig_user_id}/media"
    params: dict | None = {"fields": "id,caption,media_type,permalink,timestamp,like_count,comments_count", "limit": min(limit, 50), **auth}
    while url and len(media) < limit:
        resp = http("GET", url, headers=headers, params=params) or {}
        media += resp.get("data", [])
        url = mc.next_page_url((resp.get("paging") or {}).get("next"), host)
        params = None
    posts = []
    for m in media[:limit]:
        ins = http("GET", f"{base}/{m['id']}/insights", headers=headers, params={"metric": ",".join(metrics), **auth}) or {}
        values = {}
        for item in ins.get("data", []):
            if "total_value" in item:
                raw = (item.get("total_value") or {}).get("value", 0)
            else:
                raw = ((item.get("values") or [{}])[0]).get("value", 0)
            values[item.get("name")] = int(raw or 0) if isinstance(raw, (int, float)) else 0
        metric_out = {"likes": int(m.get("like_count", 0) or 0), "comments": int(m.get("comments_count", 0) or 0)}
        for src, dst in MAP.items():
            if src in values:
                metric_out[dst] = values[src]
        posts.append(
            {
                "platform": "instagram",
                "account": ig_user_id,
                "post_id": m["id"],
                "url": m.get("permalink", ""),
                "text": m.get("caption", "") or "",
                "posted_at": (m.get("timestamp") or "")[:10],
                "metrics": metric_out,
                "raw_insights": values,
                "tags": [f"format:{(m.get('media_type') or '').lower()}"] if m.get("media_type") else [],
            }
        )
    return posts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--api-version", required=True)
    ap.add_argument("--ig-user-id", required=True)
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--metrics", default="views,saved,shares,reach")
    ap.add_argument("--host", default="graph.facebook.com")
    ap.add_argument("--name", default="own_instagram", help="Name of the saved file (default: own_instagram)")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if not re.fullmatch(r"[a-z0-9_-]+", args.name):
            raise mc.MktError("--name may contain lowercase letters, digits, _ and -")
        metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
        if not metrics or not all(re.fullmatch(r"[a-z_]+", m) for m in metrics):
            raise mc.MktError("--metrics must be comma-separated metric names")
        posts = fetch(args.api_version, args.ig_user_id, args.limit, metrics, args.host)
        path = mc.save_run(pdir, SKILL, args.name, posts)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(posts)} posts: {path}")


if __name__ == "__main__":
    main()
