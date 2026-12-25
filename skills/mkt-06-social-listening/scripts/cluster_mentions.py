"""Group what prospects say (complaints, questions, comparisons) and count each group.

Input (--input, one or more; all are combined):
  - mentions collected from public pages:
    [{"source": "x", "url": "https://...", "text": "...", "date": "2026-11-20", "kind": "complaint"}]
    kind is optional (complaint / question / comparison / other), assigned by Claude.
  - "latest:<name>" or the file saved by `mkt_common.py x-search` (paid route): its posts are
    converted to the same shape (source "x", URL https://x.com/i/status/<id>, date).
  Author names, handles and IDs are never kept: @handles in the text are replaced with "@[handle]"
  (email addresses and phone numbers with [email] and [phone]),
  X/Twitter post URLs are rewritten to https://x.com/i/status/<id>, and URLs whose path or host
  names a person (profile and channel pages, reddit user pages, blog hosts that give each author a
  subdomain or a path such as note.com/<name>) are not stored.

Steps:
- Drop exact duplicates (after normalising width, case, whitespace and URLs)
- Group similar texts (character 3-gram Jaccard similarity >= --threshold)
- Compare with the previous run, only if it was collected the same way (the same
  listening_queries in config.json and the same set of sources); mentions found through web
  search are not a random sample, so shares from different collections cannot be compared.
  Groups are matched one to one with previous groups, most similar pairs first (similarity at
  least --threshold). Growing / shrinking compares the group's share of all mentions, not its
  count, so collecting more mentions this time does not make every group "grow". Whether the
  change in share is statistically clear is shown separately (two-proportion tests, Holm-adjusted
  over all matched groups, alpha 0.05).

Output: data/mkt-06-social-listening/<date>/clusters.json

Usage: python3 cluster_mentions.py --data-repo PATH --product SLUG --input mentions.json [latest:x_mentions] [--threshold 0.35]
"""

from __future__ import annotations

import argparse
import collections
import re
import sys
import urllib.parse
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-06-social-listening"
ALPHA = 0.05
KEEP = ("source", "url", "text", "date", "kind")
HANDLE_RE = re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{1,30}")
PERSONAL_HOSTS = ("substack.com", "hatenablog.com", "hatenablog.jp", "hateblo.jp", "blogspot.com", "medium.com", "tumblr.com",
                  "wordpress.com", "livedoor.blog", "fc2.com", "ameblo.jp", "note.com", "linkedin.com", "facebook.com")


def anonymize_url(url: str) -> str:
    """A URL without the name of the person who wrote the post ("" if it cannot be removed)."""
    parts = urllib.parse.urlsplit(url or "")
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("mobile.")
    segs = [s for s in parts.path.split("/") if s]
    if host in ("x.com", "twitter.com"):
        m = re.fullmatch(r"/(?:[^/]+|i(?:/web)?)/status/(\d+).*", parts.path)
        return f"https://x.com/i/status/{m.group(1)}" if m else ""
    if host.endswith("reddit.com"):
        return "" if not segs or segs[0] in ("user", "u") else f"https://www.reddit.com{parts.path}"
    if host in ("youtube.com", "m.youtube.com"):
        v = urllib.parse.parse_qs(parts.query).get("v")
        return f"https://www.youtube.com/watch?v={v[0]}" if segs[:1] == ["watch"] and v else ""
    if host == "youtu.be":
        return f"https://youtu.be/{segs[0]}" if segs else ""
    if host == "instagram.com":
        return f"https://www.instagram.com/{segs[0]}/{segs[1]}/" if len(segs) >= 2 and segs[0] in ("p", "reel") else ""
    if host == "tiktok.com" or any(host == h or host.endswith("." + h) for h in PERSONAL_HOSTS):
        return ""
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def anonymize_text(text: str) -> str:
    return HANDLE_RE.sub("@[handle]", mc.mask_contacts(text))


def clean(items: object) -> tuple[list[dict], int]:
    if not isinstance(items, list) or not items:
        raise mc.MktError("There are no mentions in the input")
    seen = set()
    out = []
    dupes = 0
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not (it.get("text") or "").strip():
            raise mc.MktError(f"Mention {i} has no text")
        key = mc.normalize_text(it["text"])
        if key in seen:
            dupes += 1
            continue
        seen.add(key)
        row = {k: it.get(k, "") for k in KEEP}
        row["text"] = anonymize_text(row["text"])
        row["url"] = anonymize_url(row["url"])
        out.append(row)
    return out, dupes


def build(items: list[dict], threshold: float, previous: dict | None, queries: list[str] | None = None) -> dict:
    queries = sorted(queries or [])
    groups = []
    for members in mc.cluster_texts([m["text"] for m in items], threshold=threshold):
        ms = [items[i] for i in members]
        rep = min(ms, key=lambda m: len(m["text"]))  # the shortest text usually states the point most directly
        groups.append(
            {
                "size": len(ms),
                "representative": rep["text"],
                "kinds": dict(collections.Counter(m["kind"] or "unlabelled" for m in ms)),
                "sources": dict(collections.Counter(m["source"] or "unknown" for m in ms)),
                "examples": [{"url": m["url"], "text": m["text"]} for m in ms[:5]],
                "clear_change": False,
            }
        )
    collection = sorted({m["source"] or "unknown" for m in items})
    same_way = previous is not None and previous.get("collection") == {"queries": queries, "sources": collection}
    for g in groups:
        g["trend"] = "first_run" if previous is None else ("new" if same_way else "not_compared")
    if same_way:
        prev_groups = previous.get("groups", [])
        prev_total = int(previous.get("total") or 0)
        pairs = sorted(
            ((mc.similarity(g["representative"], pg["representative"]), gi, pi) for gi, g in enumerate(groups) for pi, pg in enumerate(prev_groups)),
            reverse=True,
        )
        used_g: set[int] = set()
        used_p: set[int] = set()
        tested = []
        for sim, gi, pi in pairs:
            if sim < threshold or gi in used_g or pi in used_p:
                continue
            used_g.add(gi)
            used_p.add(pi)
            g, best = groups[gi], prev_groups[pi]
            share, prev_share = g["size"] / len(items), (best["size"] / prev_total if prev_total else 0.0)
            g["previous_size"] = best["size"]
            g["share"], g["previous_share"] = round(share, 4), round(prev_share, 4)
            g["trend"] = "growing" if share > prev_share else ("shrinking" if share < prev_share else "flat")
            direction = "greater" if g["trend"] == "growing" else "less"
            test = mc.proportion_test(g["size"], len(items), best["size"], prev_total, direction) if prev_total else {"valid": False, "p_value": None}
            tested.append((g, test))
        adjusted = mc.holm([tt["p_value"] if tt["valid"] and g["trend"] != "flat" else None for g, tt in tested])
        for (g, _), adj in zip(tested, adjusted):
            g["p_adjusted"] = adj
            g["clear_change"] = adj is not None and adj < ALPHA
    return {"threshold": threshold, "total": len(items), "collection": {"queries": queries, "sources": collection}, "groups": groups}


def from_x_search(data: object) -> object:
    """Posts saved by `mkt_common.py x-search` -> mentions (no author information is kept)."""
    if isinstance(data, dict) and data.get("source") == "x_api" and isinstance(data.get("posts"), list):
        return [
            {"source": "x", "url": f"https://x.com/i/status/{p['id']}", "text": p.get("text", ""), "date": (p.get("created_at") or "")[:10], "kind": ""}
            for p in data["posts"]
            if isinstance(p, dict) and p.get("id")
        ]
    return data


def run(data_repo: str, product: str, inputs: list[str], threshold: float) -> dict:
    pdir = mc.require_product(data_repo, product)
    if not inputs:
        raise mc.MktError("Give at least one --input")
    combined: list = []
    for v in inputs:
        part = from_x_search(mc.resolve_input(v, pdir, SKILL, "x_mentions")[1])
        if not isinstance(part, list):
            raise mc.MktError(f"{v} is not a list of mentions")
        combined += part
    items, dupes = clean(combined)
    queries = [q for q in (mc.load_config(pdir).get("listening_queries") or []) if isinstance(q, str)]
    result = build(items, threshold, mc.previous_run(pdir, SKILL, "clusters"), queries)
    result["duplicates_removed"] = dupes
    mc.save_run(pdir, SKILL, "clusters", result)
    return result


def summarize(result: dict) -> str:
    lines = [f"{result['total']} mentions ({result['duplicates_removed']} duplicates removed), {len(result['groups'])} groups"]
    if any(g["trend"] == "not_compared" for g in result["groups"]):
        lines.append("Not compared with the previous run: it used other listening_queries or other sources")
    for g in result["groups"][:15]:
        prev = ""
        if "previous_size" in g:
            clear = "clear change" if g["clear_change"] else "not a clear change"
            prev = f", share {g['previous_share']:.0%} -> {g['share']:.0%}, {clear}"
        lines.append(f"- {g['size']} [{g['trend']}{prev}] {g['representative'][:70]}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input", nargs="+", action="extend", required=True, help="Mention files and/or latest:<name> of a saved X search")
    ap.add_argument("--threshold", type=float, default=0.35)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.input, args.threshold)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
