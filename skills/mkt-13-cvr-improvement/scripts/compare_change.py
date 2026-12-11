"""Did a change raise the sign-up or first-use rate?

Input (--input):
{"design": "ab" | "before_after",
 "metric": "signup rate",
 "control":   {"label": "before / A", "visitors": 4000, "conversions": 120},
 "treatment": {"label": "after / B",  "visitors": 3800, "conversions": 150}}

Tests both directions (better and worse) with one-sided two-proportion tests and splits alpha
between them (alpha/2 each), so the overall false-alarm rate stays at alpha.
A before/after comparison is not randomised: seasonality, campaigns or traffic mix can cause
the difference. The result says so; an A/B test is preferred when the site supports it.

Output: data/mkt-13-cvr-improvement/<date>/<--name>.json

Usage: python3 compare_change.py --data-repo PATH --product SLUG --input result.json [--name change] [--alpha 0.05]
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

SKILL = "mkt-13-cvr-improvement"


def _group(g: object, label: str) -> dict:
    if not isinstance(g, dict):
        raise mc.MktError(f"{label} is missing")
    for k in ("visitors", "conversions"):
        v = g.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise mc.MktError(f"{label}: {k} must be a non-negative integer")
    if g["conversions"] > g["visitors"]:
        raise mc.MktError(f"{label}: conversions exceed visitors")
    return g


def compare(data: object, alpha: float) -> dict:
    if not (0 < alpha < 0.5):
        raise mc.MktError("alpha must be between 0 and 0.5")
    if not isinstance(data, dict) or data.get("design") not in ("ab", "before_after"):
        raise mc.MktError("design must be 'ab' or 'before_after'")
    c = _group(data.get("control"), "control")
    t = _group(data.get("treatment"), "treatment")
    better = mc.proportion_test(t["conversions"], t["visitors"], c["conversions"], c["visitors"], "greater")
    worse = mc.proportion_test(t["conversions"], t["visitors"], c["conversions"], c["visitors"], "less")
    if not better["valid"]:
        verdict = f"not enough data ({better['reason']})"
    elif better["p_value"] < alpha / 2:
        verdict = "better"
    elif worse["p_value"] < alpha / 2:
        verdict = "worse"
    else:
        verdict = "no clear difference"
    caveat = (
        "Before/after is not randomised; check for campaigns, seasonality and traffic-mix changes before crediting the change."
        if data["design"] == "before_after"
        else ""
    )
    return {
        "design": data["design"],
        "metric": data.get("metric", ""),
        "alpha": alpha,
        "control": {**c, "rate": better["rate_b"]},
        "treatment": {**t, "rate": better["rate_a"]},
        "p_better": better["p_value"],
        "p_worse": worse["p_value"],
        "verdict": verdict,
        "caveat": caveat,
    }


def run(data_repo: str, product: str, input_path: str, name: str, alpha: float) -> dict:
    if not re.fullmatch(r"[a-z0-9_-]+", name):
        raise mc.MktError("--name may contain lowercase letters, digits, _ and -")
    pdir = mc.require_product(data_repo, product)
    result = compare(mc.read_input(input_path), alpha)
    mc.save_run(pdir, SKILL, name, result)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--name", default="change")
    ap.add_argument("--alpha", type=float, default=0.05)
    args = ap.parse_args()
    try:
        r = run(args.data_repo, args.product, args.input, args.name, args.alpha)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

    def pct(v):
        return "-" if v is None else f"{v * 100:.2f}%"

    print(f"{r['metric'] or 'rate'}: {pct(r['control']['rate'])} -> {pct(r['treatment']['rate'])}: {r['verdict']}")
    if r["caveat"]:
        print(r["caveat"])


if __name__ == "__main__":
    main()
