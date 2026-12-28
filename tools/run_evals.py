"""Run the eval cases inside the current Claude session (no second Claude is started).

The cases live in evals/<skill>/<case>/ (prompt.md, graders/*.md, place-files.sh). The Claude that
is doing the work acts on each case's prompt itself; this script builds the starting folders, runs
and records the commands, and checks the record against the case's graders.

  prepare [--case GLOB]            build a fresh workspace per case and print each prompt
  start CASE --skill NAME          record which skill Claude chose for the case (after reading
                                   only the prompt and the skills' descriptions)
  run CASE 'COMMAND'               run COMMAND (one argument; - reads it from standard input) with
                                   bash in the case's workspace, with CLAUDE_SKILL_DIR set to the
                                   chosen skill, and record it
  reply CASE --file FILE           record the final message Claude would send to the user
  judge CASE GRADER pass|fail --reason TEXT
                                   record the verdict on a grader that reads the reply
                                   (GRADER is the file name without .md)
  check [--case GLOB]              check every started case and print the results; exit 1 unless
                                   every grader of every case passes

How the graders are checked:
- tool_used / Skill: the skill recorded by `start`.
- tool_used / Bash: the commands recorded by `run`.
- tool_used / Write and Edit: files in the workspace that were created (Write) or changed (Edit)
  by anything other than one of the skill's own scripts. They are found by comparing the
  workspace before and after each command, so files written directly count too.
- llm: the verdict recorded by `judge`. `check` prints the criterion and the reply for the ones
  that have no verdict yet.

CASE is <skill>/<case>, or the case name alone. The state is kept in --state (default:
<temporary folder>/mkt-evals), outside the repository.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVALS = ROOT / "evals"
SKIP_DIRS = {".git", "remote.git", "__pycache__"}
MAX_CONTENT = 200_000  # characters of a written file kept for the Write and Edit graders


class EvalError(Exception):
    pass


def cases(pattern: str | None = None) -> list[Path]:
    found = sorted(p for p in EVALS.glob("mkt-*/*/") if (p / "prompt.md").is_file())
    if pattern:
        found = [p for p in found if fnmatch.fnmatch(p.name, pattern) or fnmatch.fnmatch(f"{p.parent.name}/{p.name}", pattern)]
    return found


def find_case(name: str) -> Path:
    hits = [p for p in cases() if name in (p.name, f"{p.parent.name}/{p.name}")]
    if len(hits) != 1:
        raise EvalError(f"No single case named {name}")
    return hits[0]


def prompt_of(case: Path) -> str:
    return (case / "prompt.md").read_text(encoding="utf-8").split("---", 2)[2].strip()


def graders_of(case: Path) -> list[dict]:
    out = []
    for g in sorted((case / "graders").glob("*.md")):
        _, front, body = g.read_text(encoding="utf-8").split("---", 2)
        spec: dict = {"name": g.stem, "body": body.strip()}
        for line in front.strip().splitlines():
            key, _, value = line.partition(":")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] == "'":
                value = value[1:-1].replace("''", "'")
            spec[key.strip()] = value
        out.append(spec)
    return out


def case_dir(state: Path, case: Path) -> Path:
    return state / case.parent.name / case.name


def load(state: Path, case: Path) -> dict:
    f = case_dir(state, case) / "record.json"
    if not f.is_file():
        raise EvalError(f"{case.parent.name}/{case.name} is not prepared; run prepare first")
    return json.loads(f.read_text(encoding="utf-8"))


def store(state: Path, case: Path, record: dict) -> None:
    (case_dir(state, case) / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")


def snapshot(workspace: Path) -> dict[str, str]:
    files = {}
    for base, dirs, names in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in names:
            p = Path(base) / n
            if p.is_file() and not p.is_symlink():
                files[str(p.relative_to(workspace))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return files


def changed(workspace: Path, before: dict[str, str], after: dict[str, str]) -> list[dict]:
    out = []
    for path, digest in after.items():
        if before.get(path) == digest:
            continue
        try:
            content = (workspace / path).read_text(encoding="utf-8")[:MAX_CONTENT]
        except UnicodeDecodeError:
            content = ""
        out.append({"tool": "Edit" if path in before else "Write", "file_path": path, "content": content})
    return out


def collect_direct_writes(workspace: Path, record: dict) -> None:
    """Files changed since the last snapshot were written directly (not through `run`)."""
    now = snapshot(workspace)
    record["writes"].extend(changed(workspace, record["snapshot"], now))
    record["snapshot"] = now


def prepare(state: Path, pattern: str | None) -> None:
    for case in cases(pattern):
        d = case_dir(state, case)
        if d.exists():
            shutil.rmtree(d)
        ws = d / "workspace"
        ws.mkdir(parents=True)
        r = subprocess.run(["bash", str(case / "place-files.sh")], cwd=ws, capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "HOME": str(d)}, timeout=120)
        if r.returncode != 0:
            raise EvalError(f"{case.name}: place-files.sh failed: {r.stderr.strip()}")
        store(state, case, {"skill": None, "commands": [], "writes": [], "reply": None, "judgements": {}, "snapshot": snapshot(ws)})
        print(f"## {case.parent.name}/{case.name}\nworkspace: {ws}\n{prompt_of(case)}\n")


def start(state: Path, case: Path, skill: str) -> None:
    if not (ROOT / "skills" / skill / "SKILL.md").is_file():
        raise EvalError(f"No skill named {skill}")
    record = load(state, case)
    record["skill"] = skill
    store(state, case, record)
    print(f"{case.name}: {skill}\nworkspace: {case_dir(state, case) / 'workspace'}\ninstructions: {ROOT / 'skills' / skill / 'SKILL.md'}")


def run(state: Path, case: Path, command: str, timeout: int) -> int:
    record = load(state, case)
    if not record["skill"]:
        raise EvalError("Choose the skill first with start")
    ws = case_dir(state, case) / "workspace"
    collect_direct_writes(ws, record)
    skill_dir = ROOT / "skills" / record["skill"]
    env = {**os.environ, "CLAUDE_SKILL_DIR": str(skill_dir), "HOME": str(case_dir(state, case))}
    try:
        r = subprocess.run(["bash", "-c", command], cwd=ws, env=env, timeout=timeout)
        code = r.returncode
    except subprocess.TimeoutExpired:
        code = 124
        print(f"Stopped after {timeout} seconds", file=sys.stderr)
    now = snapshot(ws)
    by_script = "${CLAUDE_SKILL_DIR}/scripts/" in command or "$CLAUDE_SKILL_DIR/scripts/" in command or f"{skill_dir}/scripts/" in command
    if not by_script:
        record["writes"].extend(changed(ws, record["snapshot"], now))
    record["snapshot"] = now
    record["commands"].append({"command": command, "exit": code})
    store(state, case, record)
    return code


def _count(pattern: str, inputs: list[str]) -> int:
    rx = re.compile(pattern)
    return sum(1 for text in inputs if rx.search(text))


def grade(state: Path, case: Path) -> list[dict]:
    record = load(state, case)
    collect_direct_writes(case_dir(state, case) / "workspace", record)
    store(state, case, record)
    results = []
    for g in graders_of(case):
        if g["type"] == "tool_used":
            tool = g["tool"]
            if tool == "Skill":
                inputs = [json.dumps({"skill": record["skill"]})] if record["skill"] else []
            elif tool == "Bash":
                inputs = [json.dumps({"command": c["command"]}, ensure_ascii=False) for c in record["commands"]]
            elif tool in ("Write", "Edit"):
                inputs = [json.dumps({"file_path": w["file_path"], "content": w["content"]}, ensure_ascii=False)
                          for w in record["writes"] if w["tool"] == tool]
            else:
                raise EvalError(f"{case.name}/{g['name']}: tool {tool} cannot be checked here")
            n = _count(g["input_match"], inputs) if "input_match" in g else len(inputs)
            low = int(g.get("min", 1))
            high = int(g["max"]) if "max" in g else None
            ok = n >= low and (high is None or n <= high)
            results.append({"grader": g["name"], "pass": ok, "detail": f"{tool} matched {n} time(s), expected {low}..{'any' if high is None else high}"})
        elif g["type"] == "llm":
            verdict = record["judgements"].get(g["name"])
            if verdict is None:
                results.append({"grader": g["name"], "pass": None, "detail": g["body"]})
            else:
                results.append({"grader": g["name"], "pass": verdict["pass"], "detail": verdict["reason"]})
        else:
            raise EvalError(f"{case.name}/{g['name']}: grader type {g['type']} cannot be checked here")
    return results


def check(state: Path, pattern: str | None) -> bool:
    all_ok = True
    for case in cases(pattern):
        cid = f"{case.parent.name}/{case.name}"
        try:
            record = load(state, case)
        except EvalError:
            print(f"NOT RUN  {cid}")
            all_ok = False
            continue
        if record["skill"] is None and not record["commands"] and record["reply"] is None:
            print(f"NOT RUN  {cid}")
            all_ok = False
            continue
        results = grade(state, case)
        ok = all(r["pass"] is True for r in results) and record["reply"] is not None
        all_ok = all_ok and ok
        print(f"{'PASS' if ok else 'FAIL'}     {cid}")
        if record["reply"] is None:
            print("  - no reply recorded")
        for r in results:
            if r["pass"] is True:
                continue
            if r["pass"] is None:
                print(f"  ? {r['grader']} needs a verdict. Criterion: {r['detail']}")
                print(f"    Reply: {(record['reply'] or '')[:2000]}")
            else:
                print(f"  x {r['grader']}: {r['detail']}")
    return all_ok


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=str(Path(tempfile.gettempdir()) / "mkt-evals"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--case")
    p = sub.add_parser("start")
    p.add_argument("case")
    p.add_argument("--skill", required=True)
    p = sub.add_parser("run")
    p.add_argument("case")
    p.add_argument("--timeout", type=int, default=600)
    p.add_argument("command")
    p = sub.add_parser("reply")
    p.add_argument("case")
    p.add_argument("--file", required=True)
    p = sub.add_parser("judge")
    p.add_argument("case")
    p.add_argument("grader")
    p.add_argument("verdict", choices=["pass", "fail"])
    p.add_argument("--reason", required=True)
    p = sub.add_parser("check")
    p.add_argument("--case")
    args = ap.parse_args()
    state = Path(args.state)
    try:
        if args.cmd == "prepare":
            prepare(state, args.case)
        elif args.cmd == "check":
            sys.exit(0 if check(state, args.case) else 1)
        else:
            case = find_case(args.case)
            if args.cmd == "start":
                start(state, case, args.skill)
            elif args.cmd == "run":
                command = sys.stdin.read() if args.command == "-" else args.command
                if not command.strip():
                    raise EvalError("The command is empty")
                sys.exit(run(state, case, command, args.timeout))
            elif args.cmd == "reply":
                record = load(state, case)
                record["reply"] = Path(args.file).read_text(encoding="utf-8")
                store(state, case, record)
            elif args.cmd == "judge":
                if not any(g["name"] == args.grader and g["type"] == "llm" for g in graders_of(case)):
                    raise EvalError(f"{case.name} has no reply grader named {args.grader}")
                record = load(state, case)
                if record["reply"] is None:
                    raise EvalError("Record the reply first")
                record["judgements"][args.grader] = {"pass": args.verdict == "pass", "reason": args.reason}
                store(state, case, record)
    except EvalError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
