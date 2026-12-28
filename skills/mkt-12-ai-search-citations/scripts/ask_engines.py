"""Ask other AI search engines the questions through their APIs (paid; needs a grant).

Engines:
- openai: Responses API with the web_search tool, at most one search per answer
  (max_tool_calls 1); citations come from url_citation annotations
- perplexity: Agent API (POST /v1/agent) with a model named directly (for example perplexity/sonar),
  the web_search tool and at most one tool call (max_tool_calls 1); citations are the search
  results the answer marks as [n]. (The Sonar chat completions API ended on 2026-09-27.)

Each question is asked --runs times (default 3): AI answers change from one run to the next
(SparkToro and Gumshoe, 2026), so a single answer is a weak basis; citation_stats.py counts the
share of answers.

Cost: the prices come from the official pricing pages: --input-usd-per-mtok and
--output-usd-per-mtok (per million tokens) and --search-usd (per search; for Perplexity, the
web_search tool's price per invocation). Before each answer, this much is reserved:
  --input-tokens x input price + --max-output-tokens x output price + one search
--input-tokens is the expected size of the question plus the search results the engine adds;
there is no setting that caps it, so after each answer the real cost is taken from the cost the
API reports (Perplexity) or worked out from the token counts it reports (OpenAI), the unused part is returned, and an answer that cost more than was
reserved is recorded as an overrun and stops the run. --estimate prints the total reservation
for all questions and runs (for the approval in chat) and asks nothing.
A call refused with a 4xx error (except 408) did no work and is returned in full. Any other
failure (a server error, a timeout after sending, an answer in another shape) may have been billed:
its reservation stays charged and the run stops.
Answers are saved after each one, so a stop or crash keeps the answers already paid for. A
second run on the same day adds to that day's file and does not ask again what it already has.

Needs OPENAI_API_KEY / PERPLEXITY_API_KEY (or network secrets) and api.openai.com /
api.perplexity.ai allowed.

Output: data/mkt-12-ai-search-citations/<date>/answers_<engine>.json in the citation_stats.py input format.

Usage:
  python3 ask_engines.py --data-repo PATH --product SLUG --engine openai --model <model> \
      --input-usd-per-mtok 2.5 --output-usd-per-mtok 10 --search-usd 0.01 --price-source <URL> \
      --input-tokens 8000 --max-output-tokens 800 --runs 3 --estimate
  (the same without --estimate, after the amount is approved and granted)
Questions default to config.json ai_search_questions (or --questions-file, a JSON list of texts).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-12-ai-search-citations"


def ask_openai(question: str, model: str, max_tokens: int, http) -> dict:
    resp = http(
        "POST",
        "https://api.openai.com/v1/responses",
        headers=mc.bearer("OPENAI_API_KEY"),
        body={"model": model, "tools": [{"type": "web_search"}], "max_tool_calls": 1, "input": question, "max_output_tokens": max_tokens},
    )
    if not isinstance(resp, dict) or not isinstance(resp.get("output"), list) or not isinstance(resp.get("usage"), dict):
        raise ShapeError("OpenAI answered in an unexpected shape (no output or usage)")
    texts, urls, searches = [], [], 0
    for item in resp["output"]:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "web_search_call":
            searches += 1
        if item.get("type") != "message":
            continue
        for part in item.get("content") or []:
            if isinstance(part, dict) and part.get("type") == "output_text":
                texts.append(part.get("text", ""))
                urls += [a.get("url") for a in part.get("annotations") or [] if isinstance(a, dict) and a.get("type") == "url_citation" and a.get("url")]
    usage = resp["usage"]
    return {
        "answer_text": "\n".join(texts),
        "cited_urls": list(dict.fromkeys(urls)),
        "usage": {"input_tokens": int(usage.get("input_tokens") or 0), "output_tokens": int(usage.get("output_tokens") or 0), "searches": searches},
    }


def ask_perplexity(question: str, model: str, max_tokens: int, http) -> dict:
    """Perplexity's Agent API (the Sonar chat completions API ended on 2026-09-27). The model is
    named directly (for example perplexity/sonar) so its price is known, with the web search tool
    and at most one tool call."""
    resp = http(
        "POST",
        "https://api.perplexity.ai/v1/agent",
        headers=mc.bearer("PERPLEXITY_API_KEY"),
        body={"model": model, "input": question, "tools": [{"type": "web_search"}], "max_tool_calls": 1, "max_output_tokens": max_tokens},
    )
    if not isinstance(resp, dict) or not isinstance(resp.get("output"), list) or not isinstance(resp.get("usage"), dict):
        raise ShapeError("Perplexity answered in an unexpected shape (no output or usage)")
    if resp.get("status") not in ("completed", "incomplete"):  # incomplete: stopped at the output limit, still an answer
        raise ShapeError(f"Perplexity did not finish the answer (status {resp.get('status')!r})")
    texts, results = [], []
    for item in resp["output"]:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "search_results":
            results += [r for r in item.get("results") or [] if isinstance(r, dict) and r.get("url")]
        elif item.get("type") == "message":
            texts += [part.get("text", "") for part in item.get("content") or [] if isinstance(part, dict) and part.get("type") == "output_text"]
    text = "\n".join(texts)
    # the answer marks its sources as [n], n being a search result's id; without markers, every result counts
    marked = {int(n) for n in re.findall(r"\[(\d{1,3})\]", text)}
    cited = [r["url"] for r in results if r.get("id") in marked] if marked else [r["url"] for r in results]
    usage = resp["usage"]
    details = usage.get("tool_calls_details") if isinstance(usage.get("tool_calls_details"), dict) else {}
    searches = sum(int(v.get("invocation") or 0) for v in details.values() if isinstance(v, dict))
    out = {"input_tokens": int(usage.get("input_tokens") or 0), "output_tokens": int(usage.get("output_tokens") or 0), "searches": searches}
    cost = usage.get("cost") if isinstance(usage.get("cost"), dict) else {}
    total = cost.get("total_cost")
    if isinstance(total, (int, float)) and not isinstance(total, bool) and math.isfinite(total) and total >= 0:
        if str(cost.get("currency", "USD")).upper() != "USD":
            raise ShapeError(f"Perplexity reported the cost in {cost.get('currency')}, not USD")
        out["reported_usd"] = float(total)  # the list-price cost the API reports for this request
    return {"answer_text": text, "cited_urls": list(dict.fromkeys(cited)), "usage": out}


class ShapeError(mc.MktError):
    """The service answered (and billed), but not in the expected shape."""


ENGINES = {"openai": ask_openai, "perplexity": ask_perplexity}


def prices(input_per_mtok: float, output_per_mtok: float, search_usd: float) -> dict:
    vals = {"input": input_per_mtok, "output": output_per_mtok, "search": search_usd}
    for k, v in vals.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise mc.MktError(f"The {k} price must be a number of 0 or more from the official pricing page")
    return vals


def bound_usd(p: dict, input_tokens: int, max_tokens: int) -> float:
    """What one answer may cost at most when it uses the expected input and one search."""
    return input_tokens * p["input"] / 1e6 + max_tokens * p["output"] / 1e6 + p["search"]


def actual_usd(p: dict, usage: dict) -> float:
    """The cost the API reports for the request when it gives one; otherwise worked out from the
    token and search counts it reports."""
    if "reported_usd" in usage:
        return usage["reported_usd"]
    return usage["input_tokens"] * p["input"] / 1e6 + usage["output_tokens"] * p["output"] / 1e6 + usage["searches"] * p["search"]


def run(
    data_repo: str,
    product: str,
    engine: str,
    model: str,
    p: dict,
    price_source: str,
    input_tokens: int,
    max_tokens: int,
    runs: int,
    questions_file: str | None,
    estimate: bool = False,
    http=mc.http_json,
) -> dict:
    pdir = mc.require_product(data_repo, product)
    if engine not in ENGINES:
        raise mc.MktError(f"engine must be one of {sorted(ENGINES)}")
    if not model:
        raise mc.MktError("--model is required (check the provider's current model list)")
    if not 64 <= max_tokens <= 8000:
        raise mc.MktError("--max-output-tokens must be between 64 and 8000")
    if not 1 <= input_tokens <= 2_000_000:
        raise mc.MktError("--input-tokens must be between 1 and 2,000,000")
    if not 1 <= runs <= 20:
        raise mc.MktError("--runs must be between 1 and 20")
    if not price_source:
        raise mc.MktError("--price-source (the official pricing page) is required")
    questions = mc.read_input(questions_file) if questions_file else mc.load_config(pdir).get("ai_search_questions")
    if not isinstance(questions, list) or not questions or not all(isinstance(q, str) and q.strip() for q in questions):
        raise mc.MktError("No questions (config.json ai_search_questions or --questions-file)")
    questions = list(dict.fromkeys(q.strip() for q in questions))
    per_answer = bound_usd(p, input_tokens, max_tokens)
    if estimate:
        return {"estimate": {"answers": len(questions) * runs, "usd_per_answer": per_answer, "usd_total": per_answer * len(questions) * runs}}
    name = f"answers_{engine}"
    todays = pdir / "data" / SKILL / mc.today_str() / f"{name}.json"
    answers: list[dict] = mc.load_run(todays) if todays.is_file() else []
    have = {(a.get("model"), a.get("question"), a.get("run")) for a in answers}
    skipped: list[dict] = []
    stopped = ""
    service = f"{engine} {model}"
    for q in questions:
        for r in range(1, runs + 1):
            if stopped:
                skipped.append({"question": q, "run": r, "reason": stopped})
                continue
            if (model, q, r) in have:
                continue
            try:
                reserved = mc.charge(pdir, service, 1, per_answer, price_source, note=f"{q[:70]} (run {r})")
            except mc.BudgetExceeded as e:
                stopped = str(e)
                skipped.append({"question": q, "run": r, "reason": stopped})
                continue
            try:
                got = ENGINES[engine](q, model, max_tokens, http)
            except mc.HttpStatusError as e:
                if 400 <= e.status < 500 and e.status != 408:  # the request was refused before any work: not billed
                    mc.refund(pdir, service, reserved, note=f"refused with HTTP {e.status}")
                    skipped.append({"question": q, "run": r, "reason": str(e)})
                else:
                    stopped = f"{e}; it is not known whether this answer was billed, so its reservation stays charged and the run stopped"
                    skipped.append({"question": q, "run": r, "reason": stopped})
                continue
            except mc.MktError as e:  # no answer, or an answer in another shape: it may have been billed
                stopped = f"{e}; the reservation for this answer stays charged and the run stopped"
                skipped.append({"question": q, "run": r, "reason": stopped})
                continue
            cost = actual_usd(p, got["usage"]) * float(reserved) / per_answer if per_answer else 0.0
            excess = mc.settle(pdir, service, reserved, cost, note=f"{q[:70]} (run {r})")
            answers.append({"engine": engine, "model": model, "question": q, "run": r, **got})
            mc.save_run(pdir, SKILL, name, answers)
            if excess:
                stopped = f"an answer cost more than was reserved (by {excess:.4f} in the budget currency); raise --input-tokens and ask for approval again"
    mc.save_run(pdir, SKILL, name, answers)
    return {"answers": answers, "skipped": skipped, "stopped": stopped}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--engine", required=True, choices=sorted(ENGINES))
    ap.add_argument("--model", required=True)
    ap.add_argument("--input-usd-per-mtok", type=float, required=True, help="Input price per million tokens (official page)")
    ap.add_argument("--output-usd-per-mtok", type=float, required=True, help="Output price per million tokens (official page)")
    ap.add_argument("--search-usd", type=float, required=True, help="Price of one web search (official page)")
    ap.add_argument("--price-source", required=True, help="URL of the official pricing page")
    ap.add_argument("--input-tokens", type=int, required=True, help="Expected input tokens per answer, search results included")
    ap.add_argument("--max-output-tokens", type=int, default=800)
    ap.add_argument("--runs", type=int, default=3, help="How many times each question is asked")
    ap.add_argument("--questions-file")
    ap.add_argument("--estimate", action="store_true", help="Print the total to reserve and stop (nothing is asked)")
    args = ap.parse_args()
    try:
        p = prices(args.input_usd_per_mtok, args.output_usd_per_mtok, args.search_usd)
        r = run(args.data_repo, args.product, args.engine, args.model, p, args.price_source, args.input_tokens,
                args.max_output_tokens, args.runs, args.questions_file, args.estimate)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    if "estimate" in r:
        e = r["estimate"]
        print(f"{e['answers']} answers x up to {e['usd_per_answer']:.4f} USD = up to {e['usd_total']:.2f} USD (before the exchange rate)")
        return
    print(f"Answered {len(r['answers'])} so far today, skipped {len(r['skipped'])}")
    for s in r["skipped"]:
        print(f"- skipped: {s['question'][:60]} (run {s['run']}): {s['reason']}")
    if r["stopped"]:
        print(f"Stopped: {r['stopped']}")


if __name__ == "__main__":
    main()
