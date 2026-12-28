"""Stage-to-stage conversion from discovery to payment, compared with the previous period,
with the stuck stages ranked.

Input (--input, default: the latest stages.json saved by fetch_stages.py; a file in the same
shape can be passed for counts from your database or payment service):
{
  "stages": ["visit", "signup", "activate", "pay"],        # optional; default: config.json funnel_stages
  "current":  {"label": "2026-11", "counts": {"visit": 12000, "signup": 480, ...}},
  "previous": {"label": "2026-10", "counts": {...}},         # optional (first run)
  "year_ago": {"label": "2025-11", "counts": {...}},         # optional (shown to see seasonality)
  "segments": {"organic": {"current": {...}, "previous": {...}}, ...}   # optional (e.g. per channel)
}
counts = people who reached each stage after the stages before it (a closed funnel), with the same
definitions and period length in every period.

Output: data/mkt-02-growth-strategy/<date>/funnel.json and a printed summary.

Ranking (deterministic):
- Did the step's conversion fall significantly versus the previous period?
  (one-sided two-proportion tests, Holm-adjusted over every step of the total and of every
  segment, so the chance of any false "significant drop" in the run stays at alpha = 0.05)
- The same step's rate a year earlier is shown next to it: a fall that also happened a year
  earlier may be seasonal.
- Expected final-stage loss = (previous rate - current rate) x people entering the step now
  x the current conversion of every later step. Steps are ranked by significance, then by this loss.

Usage: python3 funnel.py --data-repo PATH --product SLUG [--input stages.json]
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

SKILL = "mkt-02-growth-strategy"
ALPHA = 0.05


def _counts(stages: list[str], period: dict, label: str) -> list[int]:
    counts = (period or {}).get("counts") or {}
    missing = [s for s in stages if s not in counts]
    if missing:
        raise mc.MktError(f"{label} has no count for: {', '.join(missing)}")
    vals = []
    for s in stages:
        v = counts[s]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise mc.MktError(f"{label}: the count for {s} must be a non-negative integer")
        vals.append(v)
    for a, b, sa, sb in zip(vals, vals[1:], stages, stages[1:]):
        if b > a:
            raise mc.MktError(
                f"{label}: {sb} ({b}) is larger than the earlier stage {sa} ({a}). The stage definitions or periods do not match"
            )
    return vals


def analyze(stages: list[str], current: dict, previous: dict | None, year_ago: dict | None = None) -> dict:
    cur = _counts(stages, current, current.get("label") or "current period")
    prev = _counts(stages, previous, previous.get("label") or "previous period") if previous else None
    year = _counts(stages, year_ago, year_ago.get("label") or "year-ago period") if year_ago else None
    steps = []
    for i in range(len(stages) - 1):
        step: dict = {
            "from": stages[i],
            "to": stages[i + 1],
            "current_rate": cur[i + 1] / cur[i] if cur[i] else None,
            "current_counts": [cur[i], cur[i + 1]],
            "significant_drop": False,
            "expected_final_loss": None,
        }
        if prev:
            step["previous_rate"] = prev[i + 1] / prev[i] if prev[i] else None
            step["previous_counts"] = [prev[i], prev[i + 1]]
            step["drop_test"] = mc.proportion_test(cur[i + 1], cur[i], prev[i + 1], prev[i], "less")
        if year:
            step["year_ago_rate"] = year[i + 1] / year[i] if year[i] else None
        steps.append(step)
    if prev:
        for i, step in enumerate(steps):
            if step["current_rate"] is None or step.get("previous_rate") is None:
                continue
            downstream = 1.0
            for later in steps[i + 1 :]:
                downstream *= later["current_rate"] or 0.0
            step["expected_final_loss"] = max(0.0, step["previous_rate"] - step["current_rate"]) * cur[i] * downstream
    rated = [s for s in steps if s["current_rate"] is not None]
    lowest = min(rated, key=lambda s: s["current_rate"]) if rated else None
    return {
        "stages": stages,
        "current_label": current.get("label"),
        "previous_label": previous.get("label") if previous else None,
        "year_ago_label": year_ago.get("label") if year_ago else None,
        "steps": steps,
        "overall_rate": {
            "current": cur[-1] / cur[0] if cur[0] else None,
            "previous": prev[-1] / prev[0] if prev and prev[0] else None,
            "year_ago": year[-1] / year[0] if year and year[0] else None,
        },
        "bottlenecks": [],
        "lowest_rate_step": f"{lowest['from']}->{lowest['to']}" if lowest else None,
    }


def _judge(analyses: list[dict]) -> None:
    """Holm over every drop test of the run, then rank each analysis's stuck steps."""
    tests = [s for a in analyses for s in a["steps"] if s.get("drop_test")]
    adjusted = mc.holm([s["drop_test"]["p_value"] if s["drop_test"]["valid"] else None for s in tests])
    for s, adj in zip(tests, adjusted):
        s["p_adjusted"] = adj
        s["significant_drop"] = adj is not None and adj < ALPHA
    for a in analyses:
        ranked = sorted((s for s in a["steps"] if s["expected_final_loss"]), key=lambda s: (not s["significant_drop"], -s["expected_final_loss"]))
        a["bottlenecks"] = [f"{s['from']}->{s['to']}" for s in ranked]


def run(data_repo: str, product: str, input_path: str | None) -> dict:
    pdir = mc.require_product(data_repo, product)
    _, data = mc.resolve_input(input_path, pdir, SKILL, "stages")
    if not isinstance(data, dict) or "current" not in data:
        raise mc.MktError("The input has no 'current' period")
    stages = data.get("stages") or mc.load_config(pdir).get("funnel_stages")
    if not isinstance(stages, list) or len(stages) < 2 or len(set(stages)) != len(stages):
        raise mc.MktError("At least two distinct stages are needed (input 'stages' or config funnel_stages)")
    result = {"total": analyze(stages, data["current"], data.get("previous"), data.get("year_ago")), "segments": {},
              "truncated_segments": bool(data.get("truncated_segments")), "year_ago_note": data.get("year_ago_note")}
    for name, seg in (data.get("segments") or {}).items():
        if not isinstance(seg, dict) or "current" not in seg:
            raise mc.MktError(f"Segment {name} has no 'current' period")
        result["segments"][name] = analyze(stages, seg["current"], seg.get("previous"))
    _judge([result["total"], *result["segments"].values()])
    mc.save_run(pdir, SKILL, "funnel", result)
    return result


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{v * 100:.2f}%"


def summarize(result: dict) -> str:
    t = result["total"]
    o = t["overall_rate"]
    lines = [f"Overall conversion: current {_pct(o['current'])} / previous {_pct(o['previous'])} / a year earlier {_pct(o['year_ago'])}"]
    for s in t["steps"]:
        mark = " (significant drop)" if s["significant_drop"] else ""
        loss = "" if s["expected_final_loss"] is None else f" / expected final loss {s['expected_final_loss']:.1f}"
        lines.append(
            f"- {s['from']}->{s['to']}: current {_pct(s['current_rate'])} / previous {_pct(s.get('previous_rate'))}"
            f" / a year earlier {_pct(s.get('year_ago_rate'))}{mark}{loss}"
        )
    lines.append("Stuck steps, worst first: " + (", ".join(t["bottlenecks"]) or "no step fell versus the previous period"))
    for name, seg in result["segments"].items():
        lines.append(f"[{name}] stuck steps: " + (", ".join(seg["bottlenecks"]) or "none"))
    if result.get("year_ago_note"):
        lines.append(result["year_ago_note"])
    if result.get("truncated_segments"):
        lines.append(f"Only the first {mc.GA4_FUNNEL_BREAKDOWN_LIMIT} segments were returned by GA4")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", help="Counts file (default: latest saved by fetch_stages.py)")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
