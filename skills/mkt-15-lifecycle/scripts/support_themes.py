"""Group replies and support messages by what people got stuck on.

Input (--input): [{"text": "...", "date": "2026-11-20", "stage": "setup"}]  (stage optional)
Keep the export outside the data repository: it holds what customers wrote. Email addresses and
phone numbers are left out of the grouping.

Output: data/mkt-15-lifecycle/<date>/support_themes.json with, per group, its size, its stages and
the positions of its messages in the input (no message text, so nothing a customer wrote is
stored). A few examples per group are printed for reading now, with email addresses and phone
numbers masked.

Usage: python3 support_themes.py --data-repo PATH --product SLUG --input messages.json [--threshold 0.35]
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

SKILL = "mkt-15-lifecycle"
def strip_pii(text: str) -> str:
    """Remove (not replace) email addresses and phone numbers so they do not affect grouping."""
    return mc.PHONE_RE.sub(" ", mc.EMAIL_RE.sub(" ", text))


def group(items: object, threshold: float) -> dict:
    if not isinstance(items, list) or not items:
        raise mc.MktError("There are no messages in the input")
    texts, basis, stages = [], [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not (it.get("text") or "").strip():
            raise mc.MktError(f"Message {i} has no text")
        texts.append(mc.mask_contacts(it["text"]))
        basis.append(strip_pii(it["text"]))
        stages.append(it.get("stage") or "unknown")
    groups = []
    for members in mc.cluster_texts(basis, threshold=threshold):
        groups.append(
            {
                "size": len(members),
                "stages": dict(collections.Counter(stages[i] for i in members)),
                "messages": members,
            }
        )
    return {"total": len(texts), "groups": groups, "_texts": texts}


def run(data_repo: str, product: str, input_path: str, threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    result = group(mc.read_input(input_path), threshold)
    texts = result.pop("_texts")
    mc.save_run(pdir, SKILL, "support_themes", result)
    return {**result, "examples": {gi: [texts[i][:200] for i in g["messages"][:3]] for gi, g in enumerate(result["groups"])}}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--threshold", type=float, default=0.35)
    args = ap.parse_args()
    try:
        r = run(args.data_repo, args.product, args.input, args.threshold)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"{r['total']} messages, {len(r['groups'])} groups")
    for gi, g in enumerate(r["groups"][:15]):
        by_stage = ", ".join(f"{stage} {n}" for stage, n in g["stages"].items())
        print(f"- {g['size']} messages (stage: {by_stage}):")
        for ex in r["examples"][gi]:
            print(f"    {ex[:120]}")


if __name__ == "__main__":
    main()
