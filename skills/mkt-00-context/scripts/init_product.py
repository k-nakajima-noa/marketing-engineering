"""Set up a product folder in the data repository.

Creates products/<slug>/ with context.md (basic information to fill in),
config.json (settings the other skills read) and budget.json (spending cap,
0 by default). Existing files are never overwritten.

Usage: python3 init_product.py --data-repo <path> --product <slug> [--name "Display name"]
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

CONTEXT_SECTIONS = [
    ("Product overview", "What it is (app, web service, game, digital product...) and its price."),
    ("Target customers", "Who it is for: attributes and situations."),
    ("Customer problems and reasons to buy", "What they struggle with and why they buy or use it, in the customers' own words."),
    ("Positioning and voice", "Position against competitors, brand voice, expressions never to use."),
    ("Competitors", "Names and URLs, and what customers compare."),
    ("Path to sign-up and purchase", "Stages from discovery to payment and retention, and how each is measured."),
    ("Measurement and tools", "Search Console, GA4, social accounts, ad accounts, CRM, CMS, payments, email. Include paid services already contracted."),
    ("Publishing and sending rules", "Who approves before publishing or sending, forbidden expressions, legal notes."),
    ("Development documents", "Where docs/PROJECT.md or similar live, and the product repository."),
]

DEFAULT_CONFIG = {
    "schema_version": mc.SCHEMA_VERSION,
    "display_name": "",
    "language": "",
    "site_url": "",
    "gsc_property": "",
    "ga4_property_id": "",
    "competitors": [],
    "social_accounts": {"x": "", "instagram": "", "tiktok": "", "youtube": ""},
    "listening_queries": [],
    "ai_search_questions": [],
    "brand_terms": [],
    "funnel_stages": [],
    "funnel_ga4_events": {},
    "cms": "",
    "cms_site_url": "",
    "crm": "",
    "payments": "",
    "outreach_sender": {"name": "", "organization": "", "contact": "", "optout_text": ""},
    "outreach_daily_limit": None,
    "lifecycle_rules_file": "",
}


def context_template(display_name: str) -> str:
    lines = [
        f"# {display_name}: basic information",
        "",
        "Every mkt-* skill reads this file first. Write the user's answers in their own words; do not guess.",
        "",
    ]
    for title, hint in CONTEXT_SECTIONS:
        lines += [f"## {title}", f"<!-- {hint} -->", mc.UNFILLED, ""]
    return "\n".join(lines)


def init_product(data_repo: Path | str, product: str, display_name: str | None = None) -> dict:
    info = mc.require_data_repo(data_repo)
    pdir = mc.product_dir(data_repo, product)
    pdir.mkdir(parents=True, exist_ok=True)
    created = []
    ctx = pdir / "context.md"
    if not ctx.exists():
        ctx.write_text(context_template(display_name or product), encoding="utf-8")
        created.append("context.md")
    cfg = pdir / "config.json"
    if not cfg.exists():
        mc.write_json(cfg, dict(DEFAULT_CONFIG, display_name=display_name or product))
        created.append("config.json")
    budget = pdir / "budget.json"
    if not budget.exists():
        mc.write_json(budget, mc.new_budget(info.get("currency") or "USD"))
        created.append("budget.json")
    for sub in ("data", "history", "drafts"):
        d = pdir / sub
        d.mkdir(exist_ok=True)
        if not any(d.iterdir()):
            (d / ".gitkeep").touch()
    return {"product_dir": str(pdir), "created": created}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--name", help="Display name (defaults to the product slug)")
    args = ap.parse_args()
    try:
        result = init_product(args.data_repo, args.product, args.name)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"Product folder: {result['product_dir']}")
    print("Created: " + (", ".join(result["created"]) if result["created"] else "nothing (already set up)"))


if __name__ == "__main__":
    main()
