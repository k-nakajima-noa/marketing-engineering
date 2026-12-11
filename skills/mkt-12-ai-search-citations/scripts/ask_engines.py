"""Ask other AI search engines the questions through their APIs (paid; needs a grant).

Engines:
- openai: Responses API with the web_search tool; citations come from url_citation annotations
- perplexity: Sonar chat completions; citations come from the citations / search_results fields

Cost control: --unit-price-usd is the upper bound of one question's cost that you computed
from the official pricing page (max output tokens x output price + input estimate + the
per-search fee). It is reserved before each question; --max-output-tokens caps the answer
so the bound holds. Questions are skipped once the grant would be exceeded.

Needs OPENAI_API_KEY / PERPLEXITY_API_KEY (or network secrets) and api.openai.com /
api.perplexity.ai allowed.

Output: data/mkt-12-ai-search-citations/<date>/answers_<engine>.json in the citation_stats.py input format.

Usage:
  python3 ask_engines.py --data-repo PATH --product SLUG --engine openai --model <model> \
      --unit-price-usd 0.03 --price-source <URL> [--max-output-tokens 800] [--questions-file q.json]
Questions default to config.json ai_search_questions.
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

SKILL = "mkt-12-ai-search-citations"


def ask_openai(question: str, model: str, max_tokens: int, http) -> dict:
    resp = http(
        "POST",
        "https://api.openai.com/v1/responses",
        headers=mc.bearer("OPENAI_API_KEY"),
        body={"model": model, "tools": [{"type": "web_search"}], "input": question, "max_output_tokens": max_tokens},
    ) or {}
    texts, urls = [], []
    for item in resp.get("output", []):
        if item.get("type") != "message":
            continue
        for part in item.get("content", []):
            if part.get("type") == "output_text":
                texts.append(part.get("text", ""))
                urls += [a.get("url") for a in part.get("annotations", []) if a.get("type") == "url_citation" and a.get("url")]
    return {"answer_text": "\n".join(texts), "cited_urls": list(dict.fromkeys(urls))}


def ask_perplexity(question: str, model: str, max_tokens: int, http) -> dict:
    resp = http(
        "POST",
        "https://api.perplexity.ai/chat/completions",
        headers=mc.bearer("PERPLEXITY_API_KEY"),
        body={"model": model, "messages": [{"role": "user", "content": question}], "max_tokens": max_tokens},
    ) or {}
    choice = (resp.get("choices") or [{}])[0]
    text = (choice.get("message") or {}).get("content", "")
    urls = list(resp.get("citations") or []) + [r.get("url") for r in (resp.get("search_results") or []) if r.get("url")]
    return {"answer_text": text, "cited_urls": list(dict.fromkeys(u for u in urls if u))}


ENGINES = {"openai": ask_openai, "perplexity": ask_perplexity}


def run(data_repo: str, product: str, engine: str, model: str, unit_price_usd: float, price_source: str, max_tokens: int, questions_file: str | None, http=mc.http_json) -> dict:
    pdir = mc.require_product(data_repo, product)
    if engine not in ENGINES:
        raise mc.MktError(f"engine must be one of {sorted(ENGINES)}")
    if not model:
        raise mc.MktError("--model is required (check the provider's current model list)")
    if not 64 <= max_tokens <= 8000:
        raise mc.MktError("--max-output-tokens must be between 64 and 8000")
    questions = mc.read_input(questions_file) if questions_file else mc.load_config(pdir).get("ai_search_questions")
    if not isinstance(questions, list) or not questions or not all(isinstance(q, str) and q.strip() for q in questions):
        raise mc.MktError("No questions (config.json ai_search_questions or --questions-file)")
    answers, skipped = [], []
    for q in questions:
        try:
            reserved = mc.charge(pdir, f"{engine} {model}", 1, unit_price_usd, price_source, note=q[:80])
        except mc.BudgetExceeded as e:
            skipped.append({"question": q, "reason": str(e)})
            continue
        try:
            answers.append({"engine": engine, "model": model, "question": q, **ENGINES[engine](q, model, max_tokens, http)})
        except mc.MktError as e:
            mc.refund(pdir, f"{engine} {model}", reserved, note="call failed")
            skipped.append({"question": q, "reason": str(e)})
    mc.save_run(pdir, SKILL, f"answers_{engine}", answers)
    return {"answers": answers, "skipped": skipped}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--engine", required=True, choices=sorted(ENGINES))
    ap.add_argument("--model", required=True)
    ap.add_argument("--unit-price-usd", type=float, required=True)
    ap.add_argument("--price-source", required=True)
    ap.add_argument("--max-output-tokens", type=int, default=800)
    ap.add_argument("--questions-file")
    args = ap.parse_args()
    try:
        r = run(args.data_repo, args.product, args.engine, args.model, args.unit_price_usd, args.price_source, args.max_output_tokens, args.questions_file)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Answered {len(r['answers'])}, skipped {len(r['skipped'])}")
    for s in r["skipped"]:
        print(f"- skipped: {s['question'][:60]} ({s['reason']})")


if __name__ == "__main__":
    main()
