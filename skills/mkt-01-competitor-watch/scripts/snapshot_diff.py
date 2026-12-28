"""Save this run's competitor pages and compare them with the previous run.

Input (--input, default: today's fetched.json saved by fetch_pages.py): the page texts, as JSON
  [{"competitor": "Acme", "page": "pricing", "url": "https://...", "text": "full text", "error": null,
    "read_with": "script"}]
  For a page that could not be fetched, leave text empty and put the reason in error. read_with is
  how the text was read (script, user_copy or web_fetch; default script). A page is compared only
  with a previous text read the same way; otherwise it is reported as read_differently and its
  text becomes the baseline for next time.

Output: data/mkt-01-competitor-watch/<date>/snapshots.json and changes.json.
A summary of the changes is printed.

Usage: python3 snapshot_diff.py --data-repo PATH --product SLUG [--input fetched.json]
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


def _key(item: dict) -> str:
    return f"{item['competitor']}::{item['page']}"


def validate(items: object) -> list[dict]:
    if not isinstance(items, list):
        raise mc.MktError("The input must be a list of pages")
    seen = set()
    out = []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not it.get("competitor") or not it.get("page"):
            raise mc.MktError(f"Item {i} has no competitor or page")
        k = _key(it)
        if k in seen:
            raise mc.MktError(f"Duplicate page: {k}")
        seen.add(k)
        read_with = it.get("read_with") or "script"
        if read_with not in ("script", "user_copy", "web_fetch"):
            raise mc.MktError(f"Item {i}: read_with must be script, user_copy or web_fetch")
        out.append(
            {"competitor": it["competitor"], "page": it["page"], "url": it.get("url", ""), "text": it.get("text") or "",
             "error": it.get("error"), "read_with": read_with}
        )
    return out


def compare(current: list[dict], previous: list[dict] | None) -> list[dict]:
    prev = {_key(p): p for p in (previous or [])}
    changes = []
    for item in current:
        base = {"competitor": item["competitor"], "page": item["page"], "url": item["url"]}
        if item["error"] or not item["text"].strip():
            changes.append({**base, "status": "fetch_failed", "error": item["error"] or "empty text"})
            continue
        old = prev.get(_key(item))
        if old is None or not (old.get("text") or "").strip():
            changes.append({**base, "status": "first_seen"})
            continue
        if (old.get("read_with") or "script") != item["read_with"]:
            changes.append({**base, "status": "read_differently", "before": old.get("read_with") or "script", "now": item["read_with"]})
            continue
        d = mc.text_diff(old["text"], item["text"])
        if d["changed"]:
            changes.append({**base, "status": "changed", "added": d["added"], "removed": d["removed"]})
    cur_keys = {_key(c) for c in current}
    for k, old in prev.items():
        if k not in cur_keys:
            changes.append({"competitor": old["competitor"], "page": old["page"], "url": old.get("url", ""), "status": "not_checked"})
    return changes


def run(data_repo: str, product: str, input_path: str | None, date: str | None = None) -> dict:
    pdir = mc.require_product(data_repo, product)
    date = date or mc.today_str()
    if input_path is None:
        todays = pdir / "data" / SKILL / date / "fetched.json"
        if not todays.is_file():
            raise mc.MktError("Nothing was fetched today. Run fetch_pages.py first (or pass --input)")
        input_path = str(todays)
    current = validate(mc.resolve_input(input_path, pdir, SKILL, "fetched")[1])
    previous = mc.previous_run(pdir, SKILL, "snapshots", before_date=date)
    # Keep the last good text for pages that failed this time, so the next run still has a baseline.
    prev_map = {_key(p): p for p in (previous or [])}
    to_save = []
    for item in current:
        old = prev_map.get(_key(item))
        if (item["error"] or not item["text"].strip()) and old and (old.get("text") or "").strip():
            to_save.append({**old, "error": item["error"] or "empty text", "carried_over": True})
        else:
            to_save.append(item)
    changes = compare(current, previous)
    mc.save_run(pdir, SKILL, "snapshots", to_save, date=date)
    mc.save_run(pdir, SKILL, "changes", changes, date=date)
    return {"changes": changes, "had_previous": previous is not None}


SHOWN_LINES = 20  # changed lines printed per page and direction; all of them are saved


def summarize(result: dict) -> str:
    ch = result["changes"]
    count = {s: sum(1 for c in ch if c["status"] == s) for s in ("changed", "first_seen", "read_differently", "fetch_failed", "not_checked")}
    lines = [
        f"changed {count['changed']} / first seen {count['first_seen']} / read differently (not compared) {count['read_differently']}"
        f" / fetch failed {count['fetch_failed']} / not checked this time {count['not_checked']}"
    ]
    for c in ch:
        if c["status"] == "changed":
            lines.append(f"- {c['competitor']} {c['page']}: +{len(c['added'])} / -{len(c['removed'])} lines")
            # the lines themselves, so the change can be quoted without opening the saved file
            lines.extend(f"    - {line[:200]}" for line in c["removed"][:SHOWN_LINES])
            lines.extend(f"    + {line[:200]}" for line in c["added"][:SHOWN_LINES])
            more = max(len(c["removed"]) - SHOWN_LINES, 0) + max(len(c["added"]) - SHOWN_LINES, 0)
            if more:
                lines.append(f"    ({more} more lines in the saved changes.json)")
        elif c["status"] == "read_differently":
            lines.append(f"- {c['competitor']} {c['page']}: read with {c['now']} this time and {c['before']} before; not compared")
        elif c["status"] == "fetch_failed":
            lines.append(f"- {c['competitor']} {c['page']}: fetch failed ({c['error']})")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", help="Page texts (default: today's file saved by fetch_pages.py)")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
