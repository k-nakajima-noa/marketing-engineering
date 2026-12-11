"""Repository-level checks: skills are self-contained, documented and in sync."""

import json
import re
import shutil
import subprocess
import sys
import zipfile

import pytest

from conftest import ROOT

SKILLS = sorted(p for p in (ROOT / "skills").iterdir() if p.is_dir())


def test_sixteen_skills():
    assert [p.name[:6] for p in SKILLS] == [f"mkt-{i:02d}" for i in range(16)]


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_skill_md(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
    assert m, "frontmatter with name and description"
    assert m.group(1) == skill.name
    assert 50 < len(m.group(2)) <= 1024
    assert "<!-- BEGIN COMMON RULES" in text and "### Money (the default limit is 0)" in text
    # every "scripts/<name>.py" the instructions run exists in this skill
    for name in set(re.findall(r"scripts/([a-z_]+\.py)", text)):
        assert (skill / "scripts" / name).is_file(), name


def test_sync_check():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "sync.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("script", sorted(p for p in (ROOT / "skills").glob("*/scripts/*.py") if p.name != "mkt_common.py"), ids=lambda p: f"{p.parent.parent.name}/{p.name}")
def test_script_runs_standalone(script, tmp_path):
    """Copy the skill alone (as an installed skill would be) and check --help works."""
    dest = tmp_path / script.parent.parent.name
    shutil.copytree(script.parent.parent, dest)
    r = subprocess.run([sys.executable, "-I", str(dest / "scripts" / script.name), "--help"], capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert "usage" in r.stdout.lower()


def test_common_cli_standalone(tmp_path):
    dest = tmp_path / "skill"
    shutil.copytree(SKILLS[1], dest)
    r = subprocess.run([sys.executable, "-I", str(dest / "scripts" / "mkt_common.py"), "budget", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "grant" in r.stdout


def test_end_to_end_cli(tmp_path):
    """init-data-repo -> init_product -> check, through the command line of an installed copy."""
    dest = tmp_path / "mkt-00-context"
    shutil.copytree(SKILLS[0], dest)
    data = tmp_path / "data"
    data.mkdir()
    run = lambda *a: subprocess.run([sys.executable, "-I", *map(str, a)], capture_output=True, text=True)
    assert run(dest / "scripts" / "mkt_common.py", "init-data-repo", "--data-repo", data, "--timezone", "Asia/Tokyo", "--currency", "JPY").returncode == 0
    assert run(dest / "scripts" / "init_product.py", "--data-repo", data, "--product", "demo").returncode == 0
    r = run(dest / "scripts" / "mkt_common.py", "check", "--data-repo", data, "--product", "demo")
    assert r.returncode == 1 and "Product overview" in r.stdout
    r = run(dest / "scripts" / "mkt_common.py", "budget", "grant", "--data-repo", data, "--product", "demo")
    assert r.returncode == 2 and "Error" in r.stderr
    r = run(dest / "scripts" / "init_product.py", "--data-repo", ROOT, "--product", "demo")
    assert r.returncode == 2 and "code repository" in r.stderr


def test_no_data_or_secrets_in_repo():
    tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True).stdout.split()
    assert not [f for f in tracked if f.startswith("products/") or f.endswith("mkt-data.json") or f.endswith(".env")]


def test_plugin_manifests():
    plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert plugin["name"] == "marketing-engineering" and plugin["license"] == "Apache-2.0"
    assert market["plugins"][0]["name"] == plugin["name"] and market["plugins"][0]["source"] == "./"


def test_package(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "package.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    archives = sorted((ROOT / "dist").glob("*.zip"))
    assert len(archives) == 16
    with zipfile.ZipFile(archives[3]) as z:
        names = z.namelist()
    top = archives[3].stem
    assert f"{top}/SKILL.md" in names and f"{top}/scripts/mkt_common.py" in names
    assert not [n for n in names if "__pycache__" in n]
