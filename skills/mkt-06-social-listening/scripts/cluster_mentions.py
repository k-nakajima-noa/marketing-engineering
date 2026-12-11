"""Group what prospects say (complaints, questions, comparisons) and count each group.

Input (--input):
  [{"source": "x", "url": "https://...", "text": "...", "date": "2026-11-20", "kind": "complaint"}]
  kind is optional (complaint / question / comparison / other), assigned by Claude.
  Do not include author names or handles; they are dropped if present.

Steps:
- Drop exact duplicates (after normalising width, case, whitespace and URLs)
- Group similar texts (character 3-gram Jaccard similarity >= --threshold)
- Compare with the previous run: each group is matched to the most similar previous group
  (same threshold) to show whether it is new or growing

Output: data/mkt-06-social-listening/<date>/clusters.json

Usage: python3 cluster_mentions.py --data-repo PATH --product SLUG --input mentions.json [--threshold 0.35]
"""

from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-06-social-listening"
KEEP = ("source", "url", "text", "date", "kind")


def clean(items: object) -> tuple[list[dict], int]:
    if not isinstance(items, list) or not items:
        raise mc.MktError("There are no mentions in the input")
    seen = set()
    out = []
    dupes = 0
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not (it.get("text") or "").strip():
            raise mc.MktError(f"Mention {i} has no text")
        key = mc.normalize_text(it["text"])
        if key in seen:
            dupes += 1
            continue
        seen.add(key)
        out.append({k: it.get(k, "") for k in KEEP})
    return out, dupes


def build(items: list[dict], threshold: float, previous: dict | None) -> dict:
    groups = []
    for members in mc.cluster_texts([m["text"] for m in items], threshold=threshold):
        ms = [items[i] for i in members]
        rep = min(ms, key=lambda m: len(m["text"]))  # the shortest text usually states the point most directly
        groups.append(
            {
                "size": len(ms),
                "representative": rep["text"],
                "kinds": dict(collections.Counter(m["kind"] or "unlabelled" for m in ms)),
                "sources": dict(collections.Counter(m["source"] or "unknown" for m in ms)),
                "examples": [{"url": m["url"], "text": m["text"]} for m in ms[:5]],
            }
        )
    prev_groups = (previous or {}).get("groups", [])
    for g in groups:
        best, best_sim = None, 0.0
        for pg in prev_groups:
            sim = mc.similarity(g["representative"], pg["representative"])
            if sim > best_sim:
                best, best_sim = pg, sim
        if previous is None:
            g["trend"] = "first_run"
        elif best is None or best_sim < threshold:
            g["trend"] = "new"
        else:
            g["previous_size"] = best["size"]
            g["trend"] = "growing" if g["size"] > best["size"] else ("shrinking" if g["size"] < best["size"] else "flat")
    return {"threshold": threshold, "total": len(items), "groups": groups}


def run(data_repo: str, product: str, input_path: str, threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    items, dupes = clean(mc.read_input(input_path))
    result = build(items, threshold, mc.previous_run(pdir, SKILL, "clusters"))
    result["duplicates_removed"] = dupes
    mc.save_run(pdir, SKILL, "clusters", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['total']} mentions ({result['duplicates_removed']} duplicates removed), {len(result['groups'])} groups"]
    for g in result["groups"][:15]:
        prev = f" (was {g['previous_size']})" if "previous_size" in g else ""
        lines.append(f"- {g['size']} [{g['trend']}{prev}] {g['representative'][:70]}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--threshold", type=float, default=0.35)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.threshold)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
