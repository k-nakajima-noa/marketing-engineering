"""Find ads (creatives) whose performance has dropped.

Rule:
- The recent conversion rate (conversions / clicks) is significantly lower than the baseline
  conversion rate (one-sided two-proportion test, alpha 0.05 by default).
- Ads with too little data for the normal approximation (expected successes or failures
  below 5 in either period) are not judged.
- With --min-impressions, ads with fewer recent impressions are not judged either.

Input (--input, default: the latest ads.json saved by fetch_meta_ads.py, fetch_google_ads.py or
import_ads_csv.py), or a file in the same shape:
  {"baseline_label": "...", "recent_label": "...",
   "ads": [{"ad_id": "1", "name": "A", "status": "ACTIVE",
            "baseline": {"impressions": 10000, "clicks": 300, "conversions": 30, "spend": 120.0},
            "recent":   {"impressions": 8000,  "clicks": 250, "conversions": 10, "spend": 110.0}}]}

Output: data/mkt-04-ad-rotation/<date>/fatigue.json

Usage: python3 fatigue.py --data-repo PATH --product SLUG [--input ads.json] [--alpha 0.05] [--min-impressions N]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-04-ad-rotation"


def _metrics(m: object, label: str) -> dict:
    if not isinstance(m, dict):
        raise mc.MktError(f"{label} is missing")
    out: dict[str, Any] = {}
    for k in ("impressions", "clicks", "conversions"):
        v = m.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise mc.MktError(f"{label}: {k} must be a non-negative integer")
        out[k] = v
    if out["clicks"] > out["impressions"] or out["conversions"] > out["clicks"]:
        raise mc.MktError(f"{label}: expected impressions >= clicks >= conversions")
    spend = m.get("spend")
    out["spend"] = float(spend) if isinstance(spend, (int, float)) and not isinstance(spend, bool) else None
    out["cvr"] = out["conversions"] / out["clicks"] if out["clicks"] else None
    out["cpa"] = out["spend"] / out["conversions"] if out["spend"] is not None and out["conversions"] else None
    return out


def evaluate(data: object, alpha: float = 0.05, min_impressions: int = 0) -> dict:
    if not (0 < alpha < 0.5):
        raise mc.MktError("alpha must be between 0 and 0.5")
    if not isinstance(data, dict):
        raise mc.MktError("The input must be an object with an 'ads' list")
    ads = data.get("ads")
    if not isinstance(ads, list) or not ads:
        raise mc.MktError("There are no ads in the input")
    results = []
    for ad in ads:
        aid = ad.get("ad_id") if isinstance(ad, dict) else None
        if not aid:
            raise mc.MktError("An ad has no ad_id")
        base = _metrics(ad.get("baseline"), f"{aid} baseline")
        rec = _metrics(ad.get("recent"), f"{aid} recent")
        row = {"ad_id": str(aid), "name": ad.get("name", ""), "status": ad.get("status", ""), "baseline": base, "recent": rec, "test": None}
        if rec["impressions"] < min_impressions:
            row.update(judged=False, fatigued=False, reason=f"fewer than {min_impressions} recent impressions")
        else:
            t = mc.proportion_test(rec["conversions"], rec["clicks"], base["conversions"], base["clicks"], "less")
            row["test"] = t
            if t["valid"]:
                row.update(judged=True, fatigued=t["p_value"] < alpha, reason="")
            else:
                row.update(judged=False, fatigued=False, reason=t["reason"])
        results.append(row)
    results.sort(key=lambda r: (not r["fatigued"], (r["test"] or {}).get("p_value") or 1.0))
    return {
        "alpha": alpha,
        "min_impressions": min_impressions,
        "baseline_label": data.get("baseline_label"),
        "recent_label": data.get("recent_label"),
        "ads": results,
        "fatigued_ids": [r["ad_id"] for r in results if r["fatigued"]],
    }


def run(data_repo: str, product: str, input_path: str | None, alpha: float, min_impressions: int) -> dict:
    pdir = mc.require_product(data_repo, product)
    result = evaluate(mc.resolve_input(input_path, pdir, SKILL, "ads")[1], alpha, min_impressions)
    mc.save_run(pdir, SKILL, "fatigue", result)
    return result


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.2f}%"


def summarize(result: dict) -> str:
    lines = [f"Ads whose conversion rate dropped: {len(result['fatigued_ids'])} (alpha {result['alpha']})"]
    for r in result["ads"]:
        if r["fatigued"]:
            lines.append(
                f"- {r['name'] or r['ad_id']}: CVR {_pct(r['baseline']['cvr'])} -> {_pct(r['recent']['cvr'])} (p={r['test']['p_value']:.4f})"
            )
    skipped = sum(1 for r in result["ads"] if not r["judged"])
    if skipped:
        lines.append(f"Not judged (too little data, etc.): {skipped}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", help="Ads file (default: the latest saved ads.json)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--min-impressions", type=int, default=0)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.alpha, args.min_impressions)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
