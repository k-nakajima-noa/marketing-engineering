"""Keep every skill self-contained and in sync with lib/.

- Replaces the block between the COMMON RULES markers in each skills/*/SKILL.md
  with lib/common_rules.md
- Copies lib/mkt_common.py into each skills/*/scripts/
- Copies the scripts one skill's steps borrow from another skill (SHARED) into the borrowing
  skill's scripts/, because each skill is packaged and installed on its own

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
