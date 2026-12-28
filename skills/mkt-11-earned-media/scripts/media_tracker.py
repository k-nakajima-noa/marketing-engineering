"""Track third-party media opportunities and requests (comparison articles, press requests).

The list lives in data/mkt-11-earned-media/targets.json (not dated; it is the running list).

Actions:
  add     --input found.json   Add targets: [{"outlet": "...", "url": "...", "type": "comparison_article" | "press_request" | "directory" | "other",
                                             "why": "why we fit", "deadline": "YYYY-MM-DD" (optional), "contact": "contact page or published address"}]
                                Duplicates (same URL) are skipped.
  pitch   --url URL --approved "<the user's approval in their words>"
                                Mark that the approved request was sent. Refused if this target was already
                                pitched and has not replied (no follow-up spam), or if the deadline passed.
  update  --url URL --status replied|listed|declined|no_response [--note "..."]
  report                       Counts by status and open targets ordered by deadline.

Usage: python3 media_tracker.py <action> --data-repo PATH --product SLUG [...]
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

SKILL = "mkt-11-earned-media"
TYPES = {"comparison_article", "press_request", "directory", "other"}
FINAL = {"replied", "listed", "declined", "no_response"}


def _path(pdir: Path) -> Path:
    return pdir / "data" / SKILL / "targets.json"


def load(pdir: Path) -> list[dict]:
    p = _path(pdir)
    return mc.read_state(p) if p.is_file() else []


def save(pdir: Path, targets: list[dict]) -> None:
    mc.write_json(_path(pdir), targets)


def add(pdir: Path, items: object) -> dict:
    if not isinstance(items, list) or not items:
        raise mc.MktError("Nothing to add")
    targets = load(pdir)
    urls = {t["url"] for t in targets}
    added = skipped = 0
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not it.get("outlet") or not str(it.get("url", "")).startswith(("http://", "https://")):
            raise mc.MktError(f"Target {i} needs outlet and an http(s) url")
        if it.get("type") not in TYPES:
            raise mc.MktError(f"Target {i}: type must be one of {sorted(TYPES)}")
        if it.get("deadline"):
            mc.parse_date(it["deadline"], f"target {i} deadline")
        if it["url"] in urls:
            skipped += 1
            continue
        targets.append(
            {
                "outlet": it["outlet"],
                "url": it["url"],
                "type": it["type"],
                "why": it.get("why", ""),
                "deadline": it.get("deadline"),
                "contact": it.get("contact", ""),
                "status": "found",
                "events": [{"at": mc.now().isoformat(timespec="seconds"), "status": "found"}],
            }
        )
        urls.add(it["url"])
        added += 1
    save(pdir, targets)
    return {"added": added, "skipped_duplicates": skipped}


def _find(targets: list[dict], url: str) -> dict:
    for t in targets:
        if t["url"] == url:
            return t
    raise mc.MktError(f"No target with url {url}")


def pitch(pdir: Path, url: str, approved: str) -> dict:
    if not approved.strip():
        raise mc.MktError("--approved must quote what the user approved")
    targets = load(pdir)
    t = _find(targets, url)
    if t["status"] == "pitched":
        raise mc.MktError("This target was already contacted and has not replied. Do not send again")
    if t["status"] in FINAL:
        raise mc.MktError(f"This target is closed ({t['status']})")
    if t.get("deadline") and mc.today_str() > t["deadline"]:
        raise mc.MktError("The deadline has passed")
    t["status"] = "pitched"
    t["events"].append({"at": mc.now().isoformat(timespec="seconds"), "status": "pitched", "approved": approved})
    save(pdir, targets)
    mc.append_history(pdir, SKILL, {"type": "pitch", "outlet": t["outlet"], "url": url, "approved": approved, "status": "sent"})
    return t


def update(pdir: Path, url: str, status: str, note: str) -> dict:
    if status not in FINAL:
        raise mc.MktError(f"status must be one of {sorted(FINAL)}")
    targets = load(pdir)
    t = _find(targets, url)
    t["status"] = status
    t["events"].append({"at": mc.now().isoformat(timespec="seconds"), "status": status, "note": note})
    save(pdir, targets)
    return t


def report(pdir: Path) -> dict:
    targets = load(pdir)
    counts: dict[str, int] = {}
    for t in targets:
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    open_ = sorted((t for t in targets if t["status"] == "found"), key=lambda t: (t.get("deadline") or "9999-12-31", t["outlet"]))
    return {"counts": counts, "open": open_}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["add", "pitch", "update", "report"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input")
    ap.add_argument("--url")
    ap.add_argument("--approved", default="")
    ap.add_argument("--status")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if args.action == "add":
            if not args.input:
                raise mc.MktError("add needs --input")
            r = add(pdir, mc.read_input(args.input))
            print(f"Added {r['added']}, skipped {r['skipped_duplicates']} duplicates")
        elif args.action == "pitch":
            if not args.url:
                raise mc.MktError("pitch needs --url")
            t = pitch(pdir, args.url, args.approved)
            print(f"Recorded: request sent to {t['outlet']}")
        elif args.action == "update":
            if not args.url or not args.status:
                raise mc.MktError("update needs --url and --status")
            t = update(pdir, args.url, args.status, args.note)
            print(f"{t['outlet']}: {t['status']}")
        else:
            r = report(pdir)
            print("By status: " + (", ".join(f"{k} {v}" for k, v in sorted(r["counts"].items())) or "none"))
            for t in r["open"][:20]:
                print(f"- {t['outlet']} ({t['type']}, deadline {t.get('deadline') or '-'}): {t['url']}")
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
