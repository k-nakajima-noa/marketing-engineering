"""Group replies and support messages by what people got stuck on.

Input (--input): [{"text": "...", "date": "2026-11-20", "stage": "setup"}]  (stage optional)
Remove names, email addresses and other personal details before saving the input;
the script also masks email addresses and phone-like numbers as a second line of defence.

Output: data/mkt-15-lifecycle/<date>/support_themes.json (groups with counts and short examples)

Usage: python3 support_themes.py --data-repo PATH --product SLUG --input messages.json [--threshold 0.35]
"""

from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-15-lifecycle"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\+?\d[\d\- ()]{8,}\d")


def mask(text: str) -> str:
    return PHONE_RE.sub("[phone]", EMAIL_RE.sub("[email]", text))


def strip_pii(text: str) -> str:
    """Remove (not replace) email addresses and phone numbers so they do not affect grouping."""
    return PHONE_RE.sub(" ", EMAIL_RE.sub(" ", text))


def group(items: object, threshold: float) -> dict:
    if not isinstance(items, list) or not items:
        raise mc.MktError("There are no messages in the input")
    texts, basis, stages = [], [], []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not (it.get("text") or "").strip():
            raise mc.MktError(f"Message {i} has no text")
        texts.append(mask(it["text"]))
        basis.append(strip_pii(it["text"]))
        stages.append(it.get("stage") or "unknown")
    groups = []
    for members in mc.cluster_texts(basis, threshold=threshold):
        groups.append(
            {
                "size": len(members),
                "stages": dict(collections.Counter(stages[i] for i in members)),
                "examples": [texts[i][:200] for i in members[:3]],
            }
        )
    return {"total": len(texts), "groups": groups}


def run(data_repo: str, product: str, input_path: str, threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    result = group(mc.read_input(input_path), threshold)
    mc.save_run(pdir, SKILL, "support_themes", result)
    return result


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
    for g in r["groups"][:15]:
        print(f"- {g['size']} {g['stages']}: {g['examples'][0][:80]}")


if __name__ == "__main__":
    main()
