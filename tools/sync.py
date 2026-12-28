"""Keep every skill self-contained and in sync with lib/.

- Replaces the block between the COMMON RULES markers in each skills/*/SKILL.md
  with lib/common_rules.md
- Copies lib/mkt_common.py into each skills/*/scripts/
- Copies the scripts one skill's steps borrow from another skill (SHARED) into the borrowing
  skill's scripts/, because each skill is packaged and installed on its own
- Writes the per-skill table of what each skill can do and needs into README.md and README.ja.md
  from SKILL_SETUP in lib/mkt_common.py (the same data `mkt_common.py setup` prints)

Usage:
  python3 tools/sync.py          # write
  python3 tools/sync.py --check  # fail (exit 1) if anything is out of sync (used in CI)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BEGIN = "<!-- BEGIN COMMON RULES (generated from lib/common_rules.md by tools/sync.py; do not edit here) -->"
END = "<!-- END COMMON RULES -->"
BLOCK_RE = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)


# script owned by one skill -> the skills whose steps also run it. The copy is identical, so the
# data it saves stays under the owning skill's folder in the data repository.
SHARED = {
    "mkt-07-seo-articles/scripts/wp_draft.py": ["mkt-09-rank-recovery"],
    "mkt-07-seo-articles/scripts/serp_pages.py": ["mkt-08-programmatic-seo", "mkt-09-rank-recovery"],
    "mkt-07-seo-articles/scripts/keyword_plan.py": ["mkt-08-programmatic-seo"],
    "mkt-07-seo-articles/scripts/gsc_fetch.py": ["mkt-13-cvr-improvement"],
    "mkt-13-cvr-improvement/scripts/compare_change.py": ["mkt-15-lifecycle"],
}


SETUP_BEGIN = "<!-- BEGIN SKILL SETUP (generated from SKILL_SETUP in lib/mkt_common.py by tools/sync.py; do not edit here) -->"
SETUP_END = "<!-- END SKILL SETUP -->"
SETUP_RE = re.compile(re.escape(SETUP_BEGIN) + r".*?" + re.escape(SETUP_END), re.S)
SETUP_WORDS = {
    "README.md": {"what": "what", "head": "| Skill | What it can do | What it needs |", "none": "Nothing to set", "config": "settings", "cred": "credential",
                  "hosts": "domains to allow", "from": {"competitors": "the competitors' sites", "site": "your site", "wordpress": "your WordPress site"},
                  "tools": "installed", "paid": "Paid: only when you ask and approve an amount", "sep": ", "},
    "README.ja.md": {"what": "ja", "head": "| スキル | できること | 必要なもの |", "none": "設定は不要", "config": "設定", "cred": "認証情報",
                     "hosts": "許可するドメイン", "from": {"competitors": "競合のサイト", "site": "自社サイト", "wordpress": "自社の WordPress のサイト"},
                     "tools": "インストール", "paid": "有料：依頼して金額を承認したときだけ", "sep": "、"},
}


def setup_table(readme: str) -> str:
    """The per-skill table of the README, written from SKILL_SETUP (the same data `setup` prints)."""
    sys.path.insert(0, str(ROOT / "lib"))
    import mkt_common as mc

    w = SETUP_WORDS[readme]
    rows = [w["head"], "|---|---|---|"]
    for skill, caps in mc.SKILL_SETUP.items():
        for cap in caps:
            needs = []
            if cap.get("config"):
                needs.append(f"{w['config']}: " + w["sep"].join(f"`{k}`" for k in cap["config"]))
            if cap.get("services"):
                needs.append(f"{w['cred']}: " + w["sep"].join(mc.CREDENTIALS[s]["label"] for s in cap["services"]))
            hosts = [f"`{h}`" if "." in h and " " not in h else h for h in cap.get("hosts", [])] + ([w["from"][cap["hosts_from"]]] if cap.get("hosts_from") else [])
            if hosts:
                needs.append(f"{w['hosts']}: " + w["sep"].join(hosts))
            if cap.get("tools"):
                needs.append(f"{w['tools']}: " + w["sep"].join(f"`{x}`" for x in cap["tools"]))
            if cap.get("paid"):
                needs.append(w["paid"])
            rows.append(f"| `{skill}` | {cap[w['what']]} | {'<br>'.join(needs) if needs else w['none']} |")
    return "\n".join(rows)


def skill_dirs() -> list[Path]:
    return sorted(p for p in (ROOT / "skills").iterdir() if p.is_dir())


def expected_skill_md(text: str, rules: str, name: str) -> str:
    if not text.startswith(f"---\nname: {name}\n"):
        raise SystemExit(f"{name}: the frontmatter name must match the folder name")
    if len(BLOCK_RE.findall(text)) != 1:
        raise SystemExit(f"{name}: SKILL.md must contain exactly one COMMON RULES block")
    return BLOCK_RE.sub(lambda _m: f"{BEGIN}\n{rules}\n{END}", text)


def sync(check: bool) -> list[str]:
    rules = (ROOT / "lib" / "common_rules.md").read_text(encoding="utf-8").strip()
    common = (ROOT / "lib" / "mkt_common.py").read_text(encoding="utf-8")
    stale = []
    for d in skill_dirs():
        md = d / "SKILL.md"
        text = md.read_text(encoding="utf-8")
        want = expected_skill_md(text, rules, d.name)
        if want != text:
            stale.append(str(md.relative_to(ROOT)))
            if not check:
                md.write_text(want, encoding="utf-8")
        scripts = d / "scripts"
        if not scripts.is_dir():
            stale.append(f"{d.name}/scripts (missing)")
            if not check:
                scripts.mkdir()
        copy = scripts / "mkt_common.py"
        if not copy.is_file() or copy.read_text(encoding="utf-8") != common:
            stale.append(str(copy.relative_to(ROOT)))
            if not check:
                copy.write_text(common, encoding="utf-8")
    for src, users in SHARED.items():
        text = (ROOT / "skills" / src).read_text(encoding="utf-8")
        for user in users:
            copy = ROOT / "skills" / user / "scripts" / Path(src).name
            if not copy.is_file() or copy.read_text(encoding="utf-8") != text:
                stale.append(str(copy.relative_to(ROOT)))
                if not check:
                    copy.write_text(text, encoding="utf-8")
    for readme in SETUP_WORDS:
        path = ROOT / readme
        text = path.read_text(encoding="utf-8")
        if len(SETUP_RE.findall(text)) != 1:
            raise SystemExit(f"{readme} must contain exactly one SKILL SETUP block")
        want = SETUP_RE.sub(lambda _m, r=readme: f"{SETUP_BEGIN}\n{setup_table(r)}\n{SETUP_END}", text)
        if want != text:
            stale.append(readme)
            if not check:
                path.write_text(want, encoding="utf-8")
    return stale


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    stale = sync(args.check)
    if args.check and stale:
        print("Out of sync (run python3 tools/sync.py):\n  " + "\n  ".join(stale), file=sys.stderr)
        sys.exit(1)
    print("updated: " + ", ".join(stale) if stale else "in sync")


if __name__ == "__main__":
    main()
