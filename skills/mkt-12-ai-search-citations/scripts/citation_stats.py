"""Measure how often AI search answers mention and cite you and your competitors.

Input (--input, one or more files): answers collected for the questions in config.json ai_search_questions
  [{"engine": "claude" | "openai" | "perplexity" | "...", "question": "...",
    "answer_text": "...", "cited_urls": ["https://..."]}]

Uses config.json: brand_terms (your names and variants), site_url, competitors[].name and
competitors[].urls (their domains).
- mentioned: a term appears in the answer text (after normalising width and case)
- cited: a cited URL is on the domain (or a subdomain)

Per engine: share of questions where you are mentioned / cited, the same for each competitor,
and the most cited domains. Per question: whether you gained or lost a mention or citation
compared with the previous run.

Output: data/mkt-12-ai-search-citations/<date>/citations.json

Files saved by ask_engines.py (with their {"data": [...]} wrapper) can be passed as they are.

Usage: python3 citation_stats.py --data-repo PATH --product SLUG --input answers.json [more.json ...]
"""

from __future__ import annotations

import argparse
import collections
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
    rows = []
    for i, a in enumerate(answers):
        if not isinstance(a, dict) or not a.get("engine") or not a.get("question"):
            raise mc.MktError(f"Answer {i} needs engine and question")
        text = mc.normalize_text(a.get("answer_text") or "")
        urls = [u for u in (a.get("cited_urls") or []) if isinstance(u, str) and u.startswith(("http://", "https://"))]
        per = {}
        for e in ents:
            mentioned = any(mc.normalize_text(t) in text for t in e["terms"] if t)
            cited = any(_on_domain(u, d) for u in urls for d in e["domains"])
            per[e["name"]] = {"mentioned": mentioned, "cited": cited}
        rows.append({"engine": a["engine"], "question": a["question"], "cited_domains": sorted({domain(u) for u in urls}), "entities": per})
    return rows


def summarize_rows(rows: list[dict], ents: list[dict], previous: dict | None) -> dict:
    engines: dict[str, dict] = {}
    for engine in sorted({r["engine"] for r in rows}):
        rs = [r for r in rows if r["engine"] == engine]
        dom_count = collections.Counter(d for r in rs for d in r["cited_domains"])
        engines[engine] = {
            "questions": len(rs),
            "entities": {
                e["name"]: {
                    "mention_rate": sum(r["entities"][e["name"]]["mentioned"] for r in rs) / len(rs),
                    "citation_rate": sum(r["entities"][e["name"]]["cited"] for r in rs) / len(rs),
                }
                for e in ents
            },
            "top_cited_domains": dom_count.most_common(15),
        }
    you = ents[0]["name"]
    changes = []
    if previous:
        prev = {(r["engine"], r["question"]): r["entities"].get(you, {}) for r in previous.get("rows", [])}
        for r in rows:
            p = prev.get((r["engine"], r["question"]))
            if p is None:
                continue
            now_ = r["entities"][you]
            for k in ("mentioned", "cited"):
                if now_[k] != p.get(k):
                    changes.append({"engine": r["engine"], "question": r["question"], "what": k, "now": now_[k]})
    return {"you": you, "engines": engines, "changes_since_previous": changes}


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
    for engine, e in result["engines"].items():
        me = e["entities"][result["you"]]
        lines.append(f"{engine} ({e['questions']} questions): you mentioned {me['mention_rate']:.0%}, cited {me['citation_rate']:.0%}")
        for name, s in e["entities"].items():
            if name != result["you"]:
                lines.append(f"  {name}: mentioned {s['mention_rate']:.0%}, cited {s['citation_rate']:.0%}")
        lines.append("  most cited: " + ", ".join(f"{d} ({n})" for d, n in e["top_cited_domains"][:8]))
    for c in result["changes_since_previous"]:
        lines.append(f"- {c['engine']} / {c['question'][:50]}: {c['what']} -> {c['now']}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", required=True, nargs="+")
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
