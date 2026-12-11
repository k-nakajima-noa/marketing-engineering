"""Plan one-change-at-a-time variants of a video that performed well.

Input (--input):
{
  "base_id": "ugc-2026-11-a",
  "rights": {"basis": "own" | "licensed", "evidence": "where the licence or release is stored",
             "synthetic_media_consent": true},          # required when person, face or voice changes
  "elements": {"hook": "original first line", "person": "creator A", "voice": "creator A", "cta": "..."},
  "alternatives": {"hook": ["new line 1", "new line 2"], "voice": ["voice B"]}
}

Every variant changes exactly one element, so a result can be attributed to that change.
The script refuses to plan anything when the rights are not recorded, and refuses person,
face or voice changes without explicit consent for synthetic media.

Output: data/mkt-10-ugc-variants/<date>/plan.json

Usage: python3 variant_matrix.py --data-repo PATH --product SLUG --input plan_input.json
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

SKILL = "mkt-10-ugc-variants"
IDENTITY = {"person", "face", "voice"}


def plan(data: object) -> dict:
    if not isinstance(data, dict):
        raise mc.MktError("The input must be an object")
    base_id = data.get("base_id")
    if not base_id or not re.fullmatch(r"[A-Za-z0-9_.-]+", str(base_id)):
        raise mc.MktError("base_id is required (letters, digits, _ . -)")
    rights = data.get("rights") or {}
    if rights.get("basis") not in ("own", "licensed") or not (rights.get("evidence") or "").strip():
        raise mc.MktError("Record the rights first: rights.basis must be 'own' or 'licensed' and rights.evidence must say where the proof is")
    elements = data.get("elements") or {}
    alternatives = data.get("alternatives") or {}
    if not isinstance(elements, dict) or not elements:
        raise mc.MktError("elements must describe the original video")
    if not isinstance(alternatives, dict) or not alternatives:
        raise mc.MktError("alternatives must list at least one change")
    variants = []
    for el, alts in alternatives.items():
        if el not in elements:
            raise mc.MktError(f"'{el}' is not an element of the original")
        if el in IDENTITY and rights.get("synthetic_media_consent") is not True:
            raise mc.MktError(f"Changing '{el}' needs the person's explicit consent to synthetic media (rights.synthetic_media_consent: true)")
        if not isinstance(alts, list) or not alts:
            raise mc.MktError(f"alternatives.{el} must be a non-empty list")
        for n, alt in enumerate(alts, 1):
            if alt == elements[el]:
                raise mc.MktError(f"An alternative for '{el}' is the same as the original")
            variants.append({"variant_id": f"{base_id}.{el}{n}", "changed": el, "from": elements[el], "to": alt})
    return {"base_id": base_id, "rights": rights, "elements": elements, "variants": variants}


def run(data_repo: str, product: str, input_path: str) -> dict:
    pdir = mc.require_product(data_repo, product)
    result = plan(mc.read_input(input_path))
    mc.save_run(pdir, SKILL, "plan", result)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True)
    args = ap.parse_args()
    try:
        result = run(args.data_repo, args.product, args.input)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"{len(result['variants'])} variants of {result['base_id']}:")
    for v in result["variants"]:
        print(f"- {v['variant_id']}: {v['changed']}: {str(v['from'])[:40]} -> {str(v['to'])[:40]}")


if __name__ == "__main__":
    main()
