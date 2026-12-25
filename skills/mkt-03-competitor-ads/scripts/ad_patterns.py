"""Rank competitor ads by how long they have run and group repeated messages.

Input (--input, one or more; default: the latest ads_api.json saved by ads_archive_fetch.py):
files of collected ads, or "latest" for that saved file. Every file is combined into one list:
  [{"advertiser": "Acme", "ad_id": "123", "text": "ad copy", "start_date": "2026-09-01",
    "end_date": null, "platforms": ["facebook", "instagram"], "url": "ad library URL",
    "source": "ad_library_site | ads_archive_api | connector"}]
  end_date null means still running; days are counted up to --as-of (default: today).
  The same ad found twice (same advertiser and ad_id, or same advertiser, copy and start date)
  is counted once.

Output: data/mkt-03-competitor-ads/<date>/patterns.json
- ads_by_duration: longest running first
- message_groups: groups of similar copy (by size, number of advertisers, longest run)

Assumption: advertisers keep running ads that perform, so long-running ads are more
likely to perform. Running time is not performance itself.

Usage: python3 ad_patterns.py --data-repo PATH --product SLUG [--input latest site_ads.json ...] [--as-of YYYY-MM-DD] [--threshold 0.45]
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

SKILL = "mkt-03-competitor-ads"


def analyze(ads: object, as_of: str, threshold: float = 0.45) -> dict:
    if not isinstance(ads, list) or not ads:
        raise mc.MktError("There are no ads in the input")
    today = mc.parse_date(as_of, "as_of")
    rows = []
    for i, ad in enumerate(ads):
        if not isinstance(ad, dict) or not ad.get("advertiser") or not (ad.get("text") or "").strip():
            raise mc.MktError(f"Ad {i} has no advertiser or text")
        start = mc.parse_date(ad["start_date"], f"ad {i} start_date") if ad.get("start_date") else None
        end = mc.parse_date(ad["end_date"], f"ad {i} end_date") if ad.get("end_date") else None
        days = None
        if start:
            stop = end or today
            if stop < start:
                raise mc.MktError(f"Ad {i} ends before it starts")
            days = (stop - start).days + 1
        rows.append({**ad, "index": i, "active": end is None, "running_days": days})
    by_duration = sorted(rows, key=lambda r: (r["running_days"] is None, -(r["running_days"] or 0), r["index"]))
    groups = []
    for members in mc.cluster_texts([r["text"] for r in rows], threshold=threshold):
        ms = [rows[i] for i in members]
        durations = [m["running_days"] for m in ms if m["running_days"] is not None]
        groups.append(
            {
                "size": len(ms),
                "advertisers": sorted({m["advertiser"] for m in ms}),
                "max_running_days": max(durations) if durations else None,
                "active_count": sum(1 for m in ms if m["active"]),
                "representative_text": max(ms, key=lambda m: m["running_days"] or 0)["text"],
                "ad_indexes": members,
            }
        )
    groups.sort(key=lambda g: (-g["size"], -len(g["advertisers"]), -(g["max_running_days"] or 0)))
    return {"as_of": today.isoformat(), "ads_by_duration": by_duration, "message_groups": groups}


def combine(lists: list[object]) -> list[dict]:
    """One list of ads from several sources; an ad seen in more than one source is kept once."""
    out: list[dict] = []
    seen: set[tuple] = set()
    for i, items in enumerate(lists):
        if not isinstance(items, list):
            raise mc.MktError(f"Input {i + 1} is not a list of ads")
        for ad in items:
            if not isinstance(ad, dict):
                raise mc.MktError(f"Input {i + 1} has an item that is not an ad object")
            adv = str(ad.get("advertiser") or "")
            key = (adv, "id", str(ad["ad_id"])) if ad.get("ad_id") else (adv, "text", mc.normalize_text(ad.get("text") or ""), ad.get("start_date"))
            if key in seen:
                continue
            seen.add(key)
            out.append(ad)
    return out


def run(data_repo: str, product: str, inputs: list[str] | None, as_of: str | None, threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    sources = [mc.resolve_input(v, pdir, SKILL, "ads_api")[1] for v in (inputs or ["latest"])]
    result = analyze(combine(sources), as_of or mc.today_str(), threshold)
    mc.save_run(pdir, SKILL, "patterns", result)
    return result


def summarize(result: dict) -> str:
    lines = ["Longest running ads (top 10):"]
    for r in result["ads_by_duration"][:10]:
        d = "unknown" if r["running_days"] is None else f"{r['running_days']} days"
        lines.append(f"- {r['advertiser']} / {d} / {'running' if r['active'] else 'ended'}: {r['text'][:60]}")
    lines.append("Repeated messages (groups of 2 or more):")
    repeated = [g for g in result["message_groups"] if g["size"] >= 2]
    lines += [
        f"- {g['size']} ads, {len(g['advertisers'])} advertisers, longest {g['max_running_days']} days: {g['representative_text'][:60]}"
        for g in repeated[:10]
    ] or ["- none"]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", nargs="+", action="extend", help="Ad files and/or \"latest\" (default: latest; may be repeated)")
    ap.add_argument("--as-of")
    ap.add_argument("--threshold", type=float, default=0.45, help="Character 3-gram similarity to treat copy as the same message (0-1)")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.as_of, args.threshold)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
