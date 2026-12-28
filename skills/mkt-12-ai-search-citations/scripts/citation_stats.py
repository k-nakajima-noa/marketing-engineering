"""Measure how often AI search answers mention and cite you and your competitors.

Input (--input, one or more files; may be repeated): answers collected for the questions in
config.json ai_search_questions
  [{"engine": "assistant_web_search" | "openai" | "perplexity" | "...", "question": "...", "run": 1,
    "answer_text": "...", "cited_urls": ["https://..."]}]
"assistant_web_search" is the free route: the answer the assistant wrote from a web search in this
session. It is not what an AI product shows its users, so it is reported apart from the engines.
"run" numbers repeated answers to the same question (AI answers change between runs); an answer
that appears twice (same engine, model, question and run) is counted once.

Uses config.json: brand_terms (your names and variants), site_url, competitors[].name and
competitors[].urls (their domains).
- mentioned: a term appears in the answer text (after normalising width and case). Terms written
  only in Latin letters and digits must appear as a whole word ("Demo" does not match "democracy");
  other terms (for example Japanese) match anywhere in the text.
- cited: a cited URL is on the domain (or a subdomain)

Per engine: the share of answers where you are mentioned / cited, the same for each competitor,
and the most cited domains. Against the previous run, per engine, whether your mention and
citation shares changed clearly (two-proportion tests over all answers of the engine,
Holm-adjusted over every test of the run, alpha 0.05). Per question, the share of runs that
mentioned and cited you now and last time is listed for reading, not judged: with a few runs per
question a difference is mostly chance.

Output: data/mkt-12-ai-search-citations/<date>/citations.json

Files saved by ask_engines.py (with their {"data": [...]} wrapper) can be passed as they are.

Usage: python3 citation_stats.py --data-repo PATH --product SLUG --input answers.json [more.json ...]
"""

from __future__ import annotations

import argparse
import collections
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-12-ai-search-citations"


def domain(url: str) -> str:
    host = urllib.parse.urlsplit(url).hostname or ""
    return host[4:] if host.startswith("www.") else host


ALPHA = 0.05
ASSISTANT = "assistant_web_search"


def _term_in(term: str, text: str) -> bool:
    t = mc.normalize_text(term)
    if not t:
        return False
    if re.fullmatch(r"[a-z0-9][a-z0-9 .&'-]*", t):
        return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", text) is not None
    return t in text


def _on_domain(url: str, dom: str) -> bool:
    h = domain(url)
    return bool(dom) and (h == dom or h.endswith("." + dom))


def entities(config: dict) -> list[dict]:
    you: dict[str, Any] = {"name": config.get("display_name") or "you", "terms": list(config.get("brand_terms") or []), "domains": []}
    if config.get("site_url"):
        you["domains"].append(domain(config["site_url"]))
    if not you["terms"] and not you["domains"]:
        raise mc.MktError("Set brand_terms or site_url in config.json")
    out = [{**you, "is_you": True}]
    for c in config.get("competitors") or []:
        urls = c.get("urls") or {}
        doms = sorted({domain(u) for u in (urls.values() if isinstance(urls, dict) else urls) if u})
        out.append({"name": c.get("name", ""), "terms": [c["name"], *(c.get("aliases") or [])] if c.get("name") else [], "domains": doms, "is_you": False})
    return out


def evaluate(answers: object, ents: list[dict]) -> list[dict]:
    if not isinstance(answers, list) or not answers:
        raise mc.MktError("There are no answers in the input")
    rows, seen = [], set()
    for i, a in enumerate(answers):
        if not isinstance(a, dict) or not a.get("engine") or not a.get("question"):
            raise mc.MktError(f"Answer {i} needs engine and question")
        key = (a["engine"], a.get("model", ""), a["question"], a.get("run", 1))
        if key in seen:
            continue
        seen.add(key)
        text = mc.normalize_text(a.get("answer_text") or "")
        urls = [u for u in (a.get("cited_urls") or []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
        per = {}
        for e in ents:
            mentioned = any(_term_in(term, text) for term in e["terms"] if term)
            cited = any(_on_domain(u, d) for u in urls for d in e["domains"])
            per[e["name"]] = {"mentioned": mentioned, "cited": cited}
        rows.append({"engine": a["engine"], "question": a["question"], "run": a.get("run", 1), "cited_domains": sorted({domain(u) for u in urls}), "entities": per})
    return rows


def _shares(rows: list[dict], you: str) -> dict:
    n = len(rows)
    m = sum(r["entities"][you]["mentioned"] for r in rows)
    c = sum(r["entities"][you]["cited"] for r in rows)
    return {"answers": n, "mentioned": m, "cited": c}


def summarize_rows(rows: list[dict], ents: list[dict], previous: dict | None) -> dict:
    engines: dict[str, dict] = {}
    you = ents[0]["name"]
    prev_rows = (previous or {}).get("rows", [])
    tests = []
    for engine in sorted({r["engine"] for r in rows}):
        rs = [r for r in rows if r["engine"] == engine]
        dom_count = collections.Counter(d for r in rs for d in r["cited_domains"])
        info: dict = {
            "kind": "assistant answer from a web search" if engine == ASSISTANT else "AI search engine",
            "answers": len(rs),
            "questions": len({r["question"] for r in rs}),
            "entities": {
                e["name"]: {
                    "mention_rate": sum(r["entities"][e["name"]]["mentioned"] for r in rs) / len(rs),
                    "citation_rate": sum(r["entities"][e["name"]]["cited"] for r in rs) / len(rs),
                }
                for e in ents
            },
            "top_cited_domains": dom_count.most_common(15),
            "changes": {},
        }
        prs = [r for r in prev_rows if r.get("engine") == engine and you in (r.get("entities") or {})]
        if prs:
            now_, before = _shares(rs, you), _shares(prs, you)
            for k in ("mentioned", "cited"):
                test = mc.proportion_test(now_[k], now_["answers"], before[k], before["answers"], "greater" if now_[k] / now_["answers"] >= before[k] / before["answers"] else "less")
                info["changes"][k] = {"now": now_[k] / now_["answers"], "before": before[k] / before["answers"], "test": test}
                tests.append(info["changes"][k])
        per_q = []
        for q in sorted({r["question"] for r in rs}):
            qr = [r for r in rs if r["question"] == q]
            pq = [r for r in prs if r.get("question") == q]
            entry = {"question": q, "runs": len(qr), **{k: sum(r["entities"][you][k] for r in qr) / len(qr) for k in ("mentioned", "cited")}}
            if pq:
                entry["before"] = {k: sum(r["entities"][you][k] for r in pq) / len(pq) for k in ("mentioned", "cited")}
            per_q.append(entry)
        info["per_question"] = per_q
        engines[engine] = info
    adjusted = mc.holm([c["test"]["p_value"] if c["test"]["valid"] else None for c in tests])
    for c, adj in zip(tests, adjusted):
        c["p_adjusted"] = adj
        c["clear"] = adj is not None and adj < ALPHA
    return {"you": you, "engines": engines}


def load_answers(paths: list[str]) -> list:
    answers: list = []
    for path in paths:
        data = mc.read_input(path)
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            data = data["data"]  # a file saved by ask_engines.py
        if not isinstance(data, list):
            raise mc.MktError(f"{path} does not contain a list of answers")
        answers += data
    return answers


def run(data_repo: str, product: str, input_paths: list[str]) -> dict:
    pdir = mc.require_product(data_repo, product)
    ents = entities(mc.load_config(pdir))
    rows = evaluate(load_answers(input_paths), ents)
    result = {"rows": rows, **summarize_rows(rows, ents, mc.previous_run(pdir, SKILL, "citations"))}
    mc.save_run(pdir, SKILL, "citations", result)
    return result


def summarize(result: dict) -> str:
    lines = []
    order = sorted(result["engines"], key=lambda e: (e == ASSISTANT, e))
    for engine in order:
        e = result["engines"][engine]
        me = e["entities"][result["you"]]
        lines.append(f"{engine} [{e['kind']}] ({e['questions']} questions, {e['answers']} answers): you mentioned {me['mention_rate']:.0%}, cited {me['citation_rate']:.0%}")
        for name, s in e["entities"].items():
            if name != result["you"]:
                lines.append(f"  {name}: mentioned {s['mention_rate']:.0%}, cited {s['citation_rate']:.0%}")
        lines.append("  most cited: " + ", ".join(f"{d} ({n})" for d, n in e["top_cited_domains"][:8]))
        for k, c in e["changes"].items():
            verdict = "a clear change" if c["clear"] else "not a clear change"
            lines.append(f"  {k} since last time: {c['before']:.0%} -> {c['now']:.0%} ({verdict})")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True, nargs="+", action="extend", help="Answer files (may be repeated)")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
