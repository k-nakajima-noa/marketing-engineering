"""Fetch recent public videos and their statistics for YouTube channels (free within the daily quota).

Uses channels.list (uploads playlist), playlistItems.list and videos.list, which cost 1 quota
unit per call (search.list is not used). Output is the post_rank.py input format.

Needs: an API key from a Google Cloud project with the YouTube Data API v3 enabled, either as
YOUTUBE_API_KEY or as a network secret for www.googleapis.com (header x-goog-api-key, no prefix),
and www.googleapis.com allowed.

Usage:
  python3 fetch_youtube.py --data-repo PATH --product SLUG --channel-ids UCxxx,UCyyy [--per-channel 30] [--name genre_youtube]

Output: data/mkt-05-social-content/<date>/<name>.json (use genre_youtube for other channels and
own_youtube for yours; post_rank.py reads them with --input latest:<name>).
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
API = "https://www.googleapis.com/youtube/v3"


def _key_header() -> dict:
    """The API key travels in the x-goog-api-key header (or is added by a network secret)."""
    key = mc.env_token("YOUTUBE_API_KEY")
    return {"x-goog-api-key": key} if key else {}


def fetch(channel_ids: list[str], per_channel: int, http=mc.http_json) -> list[dict]:
    if not channel_ids:
        raise mc.MktError("Give at least one channel ID")
    for c in channel_ids:
        if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", c):
            raise mc.MktError(f"Not a YouTube channel ID: {c}")
    if not 1 <= per_channel <= 200:
        raise mc.MktError("--per-channel must be between 1 and 200")
    resp = (
        http(
            "GET",
            f"{API}/channels",
            params={"part": "contentDetails,statistics,snippet", "id": ",".join(channel_ids)},
            headers=_key_header(),
        )
        or {}
    )
    posts = []
    for ch in resp.get("items", []):
        uploads = ((ch.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        followers = int((ch.get("statistics") or {}).get("subscriberCount", 0) or 0)
        title = (ch.get("snippet") or {}).get("title", ch.get("id"))
        if not uploads:
            continue
        ids: list[str] = []
        token = None
        while len(ids) < per_channel:
            params = {"part": "contentDetails", "playlistId": uploads, "maxResults": min(50, per_channel - len(ids))}
            if token:
                params["pageToken"] = token
            page = http("GET", f"{API}/playlistItems", params=params, headers=_key_header()) or {}
            ids += [it["contentDetails"]["videoId"] for it in page.get("items", [])]
            token = page.get("nextPageToken")
            if not token:
                break
        for i in range(0, len(ids), 50):
            vids = (
                http("GET", f"{API}/videos", params={"part": "snippet,statistics", "id": ",".join(ids[i : i + 50])}, headers=_key_header())
                or {}
            )
            for v in vids.get("items", []):
                s = v.get("statistics") or {}
                posts.append(
                    {
                        "platform": "youtube",
                        "account": title,
                        "post_id": v["id"],
                        "url": f"https://www.youtube.com/watch?v={v['id']}",
                        "text": (v.get("snippet") or {}).get("title", ""),
                        "posted_at": ((v.get("snippet") or {}).get("publishedAt") or "")[:10],
                        "followers": followers,
                        "metrics": {
                            "views": int(s.get("viewCount", 0) or 0),
                            "likes": int(s.get("likeCount", 0) or 0),
                            "comments": int(s.get("commentCount", 0) or 0),
                        },
                        "tags": [],
                    }
                )
    return posts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--channel-ids", required=True)
    ap.add_argument("--per-channel", type=int, default=30)
    ap.add_argument("--name", default="genre_youtube", help="Name of the saved file (default: genre_youtube)")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if not re.fullmatch(r"[a-z0-9_-]+", args.name):
            raise mc.MktError("--name may contain lowercase letters, digits, _ and -")
        posts = fetch([c.strip() for c in args.channel_ids.split(",") if c.strip()], args.per_channel)
        path = mc.save_run(pdir, SKILL, args.name, posts)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(posts)} videos: {path}")


if __name__ == "__main__":
    main()
