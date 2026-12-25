"""Compare each variant with the original on retention and sign-ups.

Input (--input):
{"base": {"id": "ugc-2026-11-a", "views": 20000, "retained": 6000, "signups": 120},
 "variants": [{"id": "ugc-2026-11-a.hook1", "views": 18000, "retained": 6300, "signups": 130}, ...]}
- retained = viewers who watched to your retention point (e.g. 3 seconds or 50%), same definition for all
- signups  = sign-ups attributed to the video (tracked link or code)

For each variant and each rate (retained/views, signups/views), a two-sided decision is made with
two one-sided tests (better / worse). Because many variants are compared with the same original,
p-values are adjusted with the Holm method to keep the chance of any false "winner" at alpha.
A variant is judged only once it and the original have the views that the latest plan of
variant_matrix.py computed in advance (views_needed); before that it is "waiting for views".

Output: data/mkt-10-ugc-variants/<date>/comparison.json

Usage: python3 compare_variants.py --data-repo PATH --product SLUG --input results.json [--alpha 0.05]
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

SKILL = "mkt-10-ugc-variants"
RATES = ("retained", "signups")


def _check(item: object, label: str) -> dict:
    if not isinstance(item, dict) or not item.get("id"):
        raise mc.MktError(f"{label} needs an id")
    for k in ("views", *RATES):
        v = item.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise mc.MktError(f"{label}: {k} must be a non-negative integer")
    for k in RATES:
        if item[k] > item["views"]:
            raise mc.MktError(f"{label}: {k} cannot exceed views")
    return item


def compare(data: object, alpha: float = 0.05) -> dict:
    if not (0 < alpha < 0.5):
        raise mc.MktError("alpha must be between 0 and 0.5")
    if not isinstance(data, dict):
        raise mc.MktError("The input must be an object")
    base = _check(data.get("base"), "base")
    variants = [_check(v, f"variant {i}") for i, v in enumerate(data.get("variants") or [])]
    if not variants:
        raise mc.MktError("There are no variants")
    tests = []  # (variant index, rate, direction, result)
    for vi, v in enumerate(variants):
        for rate in RATES:
            for direction in ("greater", "less"):
                tests.append((vi, rate, direction, mc.proportion_test(v[rate], v["views"], base[rate], base["views"], direction)))
    adjusted = mc.holm([t[3]["p_value"] if t[3]["valid"] else None for t in tests])
    out = []
    for vi, v in enumerate(variants):
        row = {"id": v["id"], "views": v["views"], "rates": {}}
        for rate in RATES:
            res = {"variant": v[rate] / v["views"] if v["views"] else None, "base": base[rate] / base["views"] if base["views"] else None}
            verdict = "not enough data"
            for (ti, r, direction, t), adj in zip(tests, adjusted):
                if ti != vi or r != rate or not t["valid"]:
                    continue
                res[f"p_{direction}_adjusted"] = adj
                verdict = "no clear difference" if verdict == "not enough data" else verdict
                if adj is not None and adj < alpha:
                    verdict = "better" if direction == "greater" else "worse"
            res["verdict"] = verdict
            row["rates"][rate] = res
        out.append(row)
    return {"alpha": alpha, "base": base, "variants": out}


def run(data_repo: str, product: str, input_path: str, alpha: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    _, plan = mc.latest_run(pdir, SKILL, "plan")
    needed = plan.get("views_needed")
    if not isinstance(needed, int) or needed < 1:
        raise mc.MktError("The latest plan has no views_needed; plan the variants again with variant_matrix.py")
    result = compare(mc.read_input(input_path), alpha)
    result["views_needed"] = needed
    base_ready = result["base"]["views"] >= needed
    for v in result["variants"]:
        if not (base_ready and v["views"] >= needed):
            for r in v["rates"].values():
                r["verdict"] = f"waiting for views ({min(v['views'], result['base']['views'])} of {needed})"
    mc.save_run(pdir, SKILL, "comparison", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"Compared with {result['base']['id']} (Holm-adjusted, alpha {result['alpha']}):"]
    for v in result["variants"]:
        parts = []
        for rate, r in v["rates"].items():
            parts.append(f"{rate} {r['base'] * 100:.2f}% -> {r['variant'] * 100:.2f}% ({r['verdict']})" if r["variant"] is not None and r["base"] is not None else f"{rate}: no views")
        lines.append(f"- {v['id']}: " + "; ".join(parts))
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--alpha", type=float, default=0.05)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.alpha)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
