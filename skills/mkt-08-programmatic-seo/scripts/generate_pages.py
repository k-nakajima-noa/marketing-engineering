"""Generate pages from a data table and a template (deterministic).

--data: JSON list of rows. Each row needs "slug" and "theme"; other keys fill the template.
        [{"slug": "crm-for-dentists", "theme": "industry", "industry": "Dentists", "tools": "<li>...</li>", ...}]
--template: a text or HTML file with {field} placeholders (Python format syntax; write {{ and }} for literal braces).
            Values are HTML-escaped unless the field name ends with "_html".

For each page the script reports how much of the text comes from the row's data rather than
the template ("data_share"). Pages where little differs from one another are thin; Claude reviews them.

Output: pages under drafts/mkt-08/<date>/pages/<slug>.html in the product folder, and
data/mkt-08-programmatic-seo/<date>/manifest.json (a second run on the same day adds to it). The
batch is recorded in history/mkt-08-programmatic-seo.jsonl as pending approval.

Usage: python3 generate_pages.py --data-repo PATH --product SLUG --data rows.json --template page.html \
           [--only-theme industry] [--limit 10]
"""

from __future__ import annotations

import argparse
import html
import re
import string
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-08-programmatic-seo"
TAG_RE = re.compile(r"<[^>]+>")


def _fields(template: str) -> set[str]:
    try:
        return {f for _, f, _, _ in string.Formatter().parse(template) if f}
    except ValueError as e:
        raise mc.MktError(f"The template has a formatting error: {e}") from e


def _visible_len(text: str) -> int:
    return len(re.sub(r"\s+", " ", TAG_RE.sub(" ", text)).strip())


def render(rows: object, template: str, only_theme: str | None, limit: int | None) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise mc.MktError("The data has no rows")
    fields = _fields(template)
    if not fields:
        raise mc.MktError("The template has no {field} placeholders")
    for f in fields:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", f):
            raise mc.MktError(f"Unsupported placeholder: {{{f}}}")
    static_len = _visible_len(string.Formatter().vformat(template, (), {f: "" for f in fields}))
    seen = set()
    pages = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            raise mc.MktError(f"Row {i} is not an object")
        slug, theme = row.get("slug"), row.get("theme")
        if not slug or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(slug)):
            raise mc.MktError(f"Row {i}: slug must be lowercase letters, digits and hyphens")
        if not theme:
            raise mc.MktError(f"Row {i}: theme is required")
        if slug in seen:
            raise mc.MktError(f"Duplicate slug: {slug}")
        seen.add(slug)
        if only_theme and theme != only_theme:
            continue
        missing = [f for f in fields if row.get(f) in (None, "")]
        if missing:
            raise mc.MktError(f"Row {slug} has no value for: {', '.join(sorted(missing))}")
        values = {f: (str(row[f]) if f.endswith("_html") else html.escape(str(row[f]))) for f in fields}
        text = template.format_map(values)
        total = _visible_len(text)
        pages.append(
            {
                "slug": slug,
                "theme": theme,
                "html": text,
                "visible_chars": total,
                "data_share": round(1 - static_len / total, 3) if total else 0.0,
            }
        )
        if limit and len(pages) >= limit:
            break
    if not pages:
        raise mc.MktError("No rows matched")
    return pages


def run(data_repo: str, product: str, data_path: str, template_path: str, only_theme: str | None, limit: int | None) -> dict:
    pdir = mc.require_product(data_repo, product)
    tpath = Path(template_path)
    if not tpath.is_file():
        raise mc.MktError(f"Template not found: {tpath}")
    if limit is not None and limit < 1:
        raise mc.MktError("--limit must be at least 1")
    pages = render(mc.read_input(data_path), tpath.read_text(encoding="utf-8"), only_theme, limit)
    date = mc.today_str()
    out_dir = pdir / "drafts" / "mkt-08" / date / "pages"
    out_dir.mkdir(parents=True, exist_ok=True)
    for p in pages:
        (out_dir / f"{p['slug']}.html").write_text(p["html"], encoding="utf-8")
    manifest = [{k: p[k] for k in ("slug", "theme", "visible_chars", "data_share")} for p in pages]
    # A second run on the same day adds to that day's manifest instead of replacing it.
    todays = pdir / "data" / SKILL / date / "manifest.json"
    earlier = mc.load_run(todays).get("pages", []) if todays.is_file() else []
    merged = {p["slug"]: p for p in earlier}
    merged.update({p["slug"]: p for p in manifest})
    mc.save_run(pdir, SKILL, "manifest", {"output_dir": str(out_dir.relative_to(pdir)), "pages": list(merged.values())}, date=date)
    mc.append_history(pdir, SKILL, {"type": "batch", "slugs": [p["slug"] for p in manifest], "output_dir": str(out_dir.relative_to(pdir)), "status": "pending_approval"})
    return {"output_dir": str(out_dir), "pages": manifest}


def summarize(result: dict) -> str:
    lines = [f"{len(result['pages'])} pages in {result['output_dir']}"]
    for p in sorted(result["pages"], key=lambda p: p["data_share"])[:10]:
        lines.append(f"- {p['slug']} ({p['theme']}): {p['visible_chars']} chars, data share {p['data_share']:.0%}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--only-theme")
    ap.add_argument("--limit", type=int)
    args = ap.parse_args()
    try:
        print(summarize(run(args.data_repo, args.product, args.data, args.template, args.only_theme, args.limit)))
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
