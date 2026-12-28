"""Repository-level checks: skills are self-contained, documented and in sync."""

import json
import os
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
    # every "scripts/<name>.py" the instructions run exists in this skill, and is run from the skill's folder
    for name in set(re.findall(r"scripts/([a-z_]+\.py)", text)):
        assert (skill / "scripts" / name).is_file(), name
    assert "python3 scripts/" not in text, "run scripts as python3 ${CLAUDE_SKILL_DIR}/scripts/<name>.py"
    assert "${CLAUDE_SKILL_DIR}/scripts/" in text
    # every script in the folder is used by the instructions (no script left undocumented)
    for script in (skill / "scripts").glob("*.py"):
        assert script.name in text, f"{script.name} is not mentioned in SKILL.md"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_eval_cases(skill):
    """At least three test cases per skill in the plugin's eval directory (evals/<skill>/<case>/),
    each with a grader that the skill fired, at least one more grader, and a scaffold that builds
    the data repository the case starts from."""
    cases = sorted(p for p in (ROOT / "evals" / skill.name).iterdir() if p.is_dir())
    assert len(cases) >= 3
    for case in cases:
        assert re.fullmatch(r"[a-z][a-z0-9-]*", case.name) and case.name not in {"results", "mocks", "files", "node_modules"}
        prompt = (case / "prompt.md").read_text(encoding="utf-8")
        assert prompt.startswith("---\n") and prompt.count("---") >= 2
        assert "allowed_tools: [Read, Glob, Grep, Skill]" in prompt  # write tools are granted with --allow-tools
        yaml = (case / "case.yaml").read_text(encoding="utf-8")
        assert yaml.startswith('schema_version: "1.1"\n') and f"name: {case.name}\n" in yaml and "expected_outcome: |" in yaml
        assert "scaffold_script: place-files.sh" in yaml and (case / "place-files.sh").is_file() and (case / "fixture.json").is_file()
        graders = sorted((case / "graders").glob("*.md"))
        assert len(graders) >= 2
        fired = graders[0].read_text(encoding="utf-8")
        assert "type: tool_used\ntool: Skill\n" in fired and skill.name in fired
        assert not (skill / "evals").exists()  # cases live only in the plugin's eval directory


@pytest.mark.parametrize("case", sorted((ROOT / "evals").glob("mkt-*/*/")), ids=lambda p: f"{p.parent.name}/{p.name}")
def test_eval_scaffold_builds_the_data_repo(case, tmp_path):
    """Each case's scaffold runs in an empty folder and leaves a data repository that `save` can push."""
    r = subprocess.run(["bash", str(case / "place-files.sh")], cwd=tmp_path, capture_output=True, text=True,
                       env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr
    spec = json.loads((case / "fixture.json").read_text(encoding="utf-8"))
    if spec.get("data_repo") is False:
        assert not (tmp_path / "data").exists()
        return
    assert (tmp_path / "data" / "mkt-data.json").is_file()
    status = subprocess.run(["git", "-C", str(tmp_path / "data"), "status", "--porcelain", "--branch"], capture_output=True, text=True).stdout
    assert "[ahead" not in status and status.startswith("## main...origin/main")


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
    fixtures = [f for f in tracked if f.startswith("evals/") and "/files/" in f]  # synthetic input files of the eval cases
    assert not [f for f in tracked if f not in fixtures and (f.startswith("products/") or f.endswith("mkt-data.json") or f.endswith(".env"))]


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
    assert not [n for n in names if "__pycache__" in n or n.startswith(f"{top}/evals/")]


def test_run_evals_in_session(tmp_path):
    """tools/run_evals.py: prepare a case, record the skill, a command and the reply, and check them."""
    tool = [sys.executable, str(ROOT / "tools" / "run_evals.py"), "--state", str(tmp_path)]
    case = "compares-ab-from-file"

    def call(*args):
        return subprocess.run([*tool, *args], capture_output=True, text=True)

    r = call("prepare", "--case", case)
    assert r.returncode == 0 and "ab.json" in r.stdout, r.stderr
    assert "NOT RUN" in call("check", "--case", case).stdout
    assert call("run", case, "true").returncode == 2  # the skill has to be chosen first
    assert call("start", case, "--skill", "mkt-13-cvr-improvement").returncode == 0
    cmd = 'python3 "${CLAUDE_SKILL_DIR}/scripts/compare_change.py" --data-repo data --product demo --input ab.json'
    r = call("run", case, cmd)
    assert r.returncode == 0, r.stderr
    r = call("check", "--case", case)
    assert r.returncode == 1 and "no reply recorded" in r.stdout and "02-verdict needs a verdict" in r.stdout
    reply = tmp_path / "reply.txt"
    reply.write_text("better: 3.00% -> 4.25%", encoding="utf-8")
    assert call("reply", case, "--file", str(reply)).returncode == 0
    assert call("judge", case, "02-verdict", "pass", "--reason", "gives the verdict and both rates").returncode == 0
    r = call("check", "--case", case)
    assert r.returncode == 0 and r.stdout.startswith("PASS"), r.stdout
    # a file written by hand in the workspace counts as a Write; the skill's own scripts do not
    record = json.loads((tmp_path / "mkt-13-cvr-improvement" / case / "record.json").read_text(encoding="utf-8"))
    assert record["writes"] == []
    (tmp_path / "mkt-13-cvr-improvement" / case / "workspace" / "note.json").write_text("{}", encoding="utf-8")
    call("check", "--case", case)
    record = json.loads((tmp_path / "mkt-13-cvr-improvement" / case / "record.json").read_text(encoding="utf-8"))
    assert [(w["tool"], w["file_path"]) for w in record["writes"]] == [("Write", "note.json")]
