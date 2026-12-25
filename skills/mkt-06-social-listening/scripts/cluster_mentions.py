"""Group what prospects say (complaints, questions, comparisons) and count each group.

Input (--input, one or more; all are combined):
  - mentions collected from public pages:
    [{"source": "x", "url": "https://...", "text": "...", "date": "2026-11-20", "kind": "complaint"}]
    kind is optional (complaint / question / comparison / other), assigned by Claude.
  - "latest:<name>" or the file saved by `mkt_common.py x-search` (paid route): its posts are
    converted to the same shape (source "x", URL https://x.com/i/status/<id>, date).
  Author names, handles and IDs are never kept.

Steps:
- Drop exact duplicates (after normalising width, case, whitespace and URLs)
- Group similar texts (character 3-gram Jaccard similarity >= --threshold)
- Compare with the previous run: each group is matched to the most similar previous group
  (same threshold). Growing / shrinking compares the group's share of all mentions, not its
  count, so collecting more mentions this time does not make every group "grow". Whether the
  change in share is statistically clear is shown separately (two-proportion test, alpha 0.05).

Output: data/mkt-06-social-listening/<date>/clusters.json

Usage: python3 cluster_mentions.py --data-repo PATH --product SLUG --input mentions.json [latest:x_mentions] [--threshold 0.35]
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
ALPHA = 0.05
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
            prev_total = int(previous.get("total") or 0)
            share, prev_share = g["size"] / len(items), (best["size"] / prev_total if prev_total else 0.0)
            g["previous_size"] = best["size"]
            g["share"], g["previous_share"] = round(share, 4), round(prev_share, 4)
            g["trend"] = "growing" if share > prev_share else ("shrinking" if share < prev_share else "flat")
            direction = "greater" if g["trend"] == "growing" else "less"
            test = mc.proportion_test(g["size"], len(items), best["size"], prev_total, direction) if prev_total else {"valid": False}
            g["clear_change"] = bool(g["trend"] != "flat" and test["valid"] and test["p_value"] < ALPHA)
    return {"threshold": threshold, "total": len(items), "groups": groups}


def from_x_search(data: object) -> object:
    """Posts saved by `mkt_common.py x-search` -> mentions (no author information is kept)."""
    if isinstance(data, dict) and data.get("source") == "x_api" and isinstance(data.get("posts"), list):
        return [
            {"source": "x", "url": f"https://x.com/i/status/{p['id']}", "text": p.get("text", ""), "date": (p.get("created_at") or "")[:10], "kind": ""}
            for p in data["posts"]
            if isinstance(p, dict) and p.get("id")
        ]
    return data


def run(data_repo: str, product: str, inputs: list[str], threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not inputs:
        raise mc.MktError("Give at least one --input")
    combined: list = []
    for v in inputs:
        part = from_x_search(mc.resolve_input(v, pdir, SKILL, "x_mentions")[1])
        if not isinstance(part, list):
            raise mc.MktError(f"{v} is not a list of mentions")
        combined += part
    items, dupes = clean(combined)
    result = build(items, threshold, mc.previous_run(pdir, SKILL, "clusters"))
    result["duplicates_removed"] = dupes
    mc.save_run(pdir, SKILL, "clusters", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['total']} mentions ({result['duplicates_removed']} duplicates removed), {len(result['groups'])} groups"]
    for g in result["groups"][:15]:
        prev = ""
        if "previous_size" in g:
            clear = "clear change" if g["clear_change"] else "not a clear change"
            prev = f", share {g['previous_share']:.0%} -> {g['share']:.0%}, {clear}"
        lines.append(f"- {g['size']} [{g['trend']}{prev}] {g['representative'][:70]}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", nargs="+", required=True, help="Mention files and/or latest:<name> of a saved X search")
    ap.add_argument("--threshold", type=float, default=0.35)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.threshold)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
