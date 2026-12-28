"""Build one ZIP archive per skill into dist/ (for uploading to the Claude app: Customize > Skills).

Each archive holds one top-level folder named after the skill, containing
SKILL.md and its scripts/. Run tools/sync.py --check first. The eval cases live in the plugin's
evals/ directory, outside the skill folders, so they are never packaged.

Usage: python3 tools/package.py
"""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"__pycache__", ".pytest_cache"}


def package() -> list[Path]:
    dist = ROOT / "dist"
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir()
    built = []
    for d in sorted(p for p in (ROOT / "skills").iterdir() if p.is_dir()):
        archive = dist / f"{d.name}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(d.rglob("*")):
                rel = f.relative_to(d)
                if f.is_file() and not (set(rel.parts) & SKIP_DIRS):
                    z.write(f, Path(d.name) / rel)
        built.append(archive)
    return built


if __name__ == "__main__":
    for path in package():
        print(path.relative_to(ROOT))
