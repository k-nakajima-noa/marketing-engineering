"""Turn a post analytics export (TikTok, X, or any platform) into the post_rank.py input.

One row per post. Name the columns that hold each value; the names differ by platform and
language, so they are given as options. Metrics without a column count as 0. Numbers may
contain thousands separators; give --decimal-comma when the export uses "." for thousands and ","
for decimals (1.234). Report title lines above the header are skipped; UTF-8, UTF-16 and
Shift_JIS, comma or tab separated, are read. Dates are read as YYYY-MM-DD or YYYY/M/D (a time
after them is ignored); for any other format give it with --date-format (for example "%b %d, %Y").
A post ID that appears on several rows stops the import, unless --sum-duplicates says the rows
are parts of one post (for example one row per day) to be added up.

Output: data/mkt-05-social-content/<date>/<name>.json (post_rank.py reads it with --input latest:<name>).

Usage:
  python3 import_posts_csv.py --data-repo PATH --product SLUG --csv export.csv --platform tiktok --account @you \
      --id-col "Video ID" [--url-col ...] [--text-col ...] [--date-col ...] [--views-col ...] [--likes-col ...] \
      [--comments-col ...] [--shares-col ...] [--saves-col ...] [--followers N] [--date-format "%b %d, %Y"] \
      [--decimal-comma] [--sum-duplicates] --name own_tiktok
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
METRICS = ("views", "likes", "comments", "shares", "saves")


def convert(
    path: str,
    platform: str,
    account: str,
    cols: dict[str, str | None],
    followers: int | None,
    date_format: str | None = None,
    decimal: str | None = None,
    sum_duplicates: bool = False,
) -> list[dict]:
    if not re.fullmatch(r"[a-z0-9_]+", platform):
        raise mc.MktError("--platform must be lowercase letters, digits and _ (e.g. tiktok, x)")
    if not cols.get("id"):
        raise mc.MktError("--id-col is required")
    posts: dict[str, dict] = {}
    duplicates: set[str] = set()
    for n, row in enumerate(mc.read_csv_rows(path, header_has=[cols["id"] or ""]), 1):
        pid = mc.csv_column(row, cols["id"] or "", "post ID")
        if not pid:
            continue
        metrics = {}
        for m in METRICS:
            col = cols.get(m)
            if col:
                metrics[m] = int(mc.parse_number(mc.csv_column(row, col, m), f"{path} row {n} {m}", decimal))
        posted = mc.csv_column(row, cols["date"], "date") if cols.get("date") else ""
        if posted:
            posted = mc.parse_export_date(posted, f"{path} row {n} date", date_format).isoformat()
        if pid in posts:
            duplicates.add(pid)
            if sum_duplicates:
                for m, v in metrics.items():
                    posts[pid]["metrics"][m] = posts[pid]["metrics"].get(m, 0) + v
                if posted and (not posts[pid]["posted_at"] or posted < posts[pid]["posted_at"]):
                    posts[pid]["posted_at"] = posted
            continue
        post = {
            "platform": platform,
            "account": account,
            "post_id": pid,
            "url": mc.csv_column(row, cols["url"], "url") if cols.get("url") else "",
            "text": mc.csv_column(row, cols["text"], "text") if cols.get("text") else "",
            "posted_at": posted,
            "metrics": metrics,
            "tags": [],
        }
        if followers is not None:
            post["followers"] = followers
        posts[pid] = post
    if duplicates and not sum_duplicates:
        raise mc.MktError(
            f"These post IDs are on several rows: {', '.join(sorted(duplicates)[:10])}. Export one row per post, "
            "or give --sum-duplicates if the rows are parts of one post to be added up"
        )
    if not posts:
        raise mc.MktError(f"{path} has no rows with a post ID")
    return list(posts.values())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--platform", required=True)
    ap.add_argument("--account", default="")
    ap.add_argument("--id-col", required=True)
    for c in ("url", "text", "date", *METRICS):
        ap.add_argument(f"--{c}-col")
    ap.add_argument("--followers", type=int, help="Follower count of the account, used when views are missing")
    ap.add_argument("--date-format", help="strptime format of the date column, when it is not YYYY-MM-DD or YYYY/M/D")
    ap.add_argument("--decimal-comma", action="store_true", help="The export writes 1.234 for a thousand and 12,5 for decimals")
    ap.add_argument("--sum-duplicates", action="store_true", help="Add up rows that share a post ID (for example one row per day)")
    ap.add_argument("--name", required=True, help="Name of the saved file, e.g. own_tiktok or genre_x")
    args = ap.parse_args()
    cols = {"id": args.id_col, **{c: getattr(args, f"{c}_col") for c in ("url", "text", "date", *METRICS)}}
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if args.followers is not None and args.followers < 0:
            raise mc.MktError("--followers must not be negative")
        posts = convert(args.csv, args.platform, args.account, cols, args.followers, args.date_format,
                        "," if args.decimal_comma else None, args.sum_duplicates)
        path = mc.save_run(pdir, SKILL, args.name, posts)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Saved {len(posts)} posts: {path}")


if __name__ == "__main__":
    main()
