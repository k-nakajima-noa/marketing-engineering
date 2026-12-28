"""Build the data repository an eval case starts from (called by each case's place-files.sh).

Every case works on ./data, a git repository with a bare remote (./remote.git), set up with the
same commands the skills use (init-data-repo, init_product, config set...), so a case can run the
whole flow up to `mkt_common.py save`. What differs per case is in the case's fixture.json:

{
  "context": "full" | "partial" | "none",   # "full" (default): every context.md section filled;
                                            # "partial": only the first three; "none": no product
  "config": {"<key>": <value>},             # set with the same checks as `config set`
  "runs": [{"skill": "mkt-01-competitor-watch", "name": "snapshots", "date": "2026-01-01", "data": ...}],
  "today_runs": [{"skill": "...", "name": "...", "data": ...}],   # saved with today's date
  "targets": [{"outlet": "...", "url": "...", "type": "...", "why": "...", "contact": "...", "status": "pitched"}],
                                            # mkt-11's tracker, as media_tracker.py writes it
  "history": [{"skill": "mkt-11-earned-media", "type": "pitch", "status": "sent", "fields": {...}}],
  "drafts": {"products/demo/drafts/mkt-05/2026-11-01/script-1.md": "text"},
  "data_repo": true,                        # false: no ./data at all
  "skills_repo": false                      # true: the workspace looks like this skills repository
}

Usage (from place-files.sh, in the empty workspace): python3 <repo>/tools/eval_fixture.py <case dir>
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import mkt_common as mc  # noqa: E402

CONTEXT = {
    "Product overview": "Demo is a web CRM for small clinics (1-10 staff). 3,000 JPY per month per clinic, 14-day free trial.",
    "Target customers": "Owners and office managers of small dental and medical clinics in Japan who manage patients in spreadsheets.",
    "Customer problems and reasons to buy": "Reminders are sent by hand and patients miss appointments; owners want something set up in a day without IT staff.",
    "Positioning and voice": "Simpler and cheaper than Acme. Plain, friendly Japanese; never 'No.1' or 'best'.",
    "Competitors": "Acme (acme.example) and Beta (beta.example); customers compare price, reminders and setup time.",
    "Path to sign-up and purchase": "Search or social -> landing page -> sign-up (trial) -> first reminder sent -> paid plan. Measured in GA4.",
    "Measurement and tools": "Search Console and GA4 set up; Meta ads account; WordPress blog; no CRM; Stripe for payments.",
    "Publishing and sending rules": "The owner approves every post, page change and message before it goes out.",
    "Development documents": "docs/PROJECT.md in the product repository (not attached here).",
}


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def build(case_dir: Path, work: Path) -> None:
    spec = json.loads((case_dir / "fixture.json").read_text(encoding="utf-8")) if (case_dir / "fixture.json").is_file() else {}
    if spec.get("skills_repo"):
        (work / ".claude-plugin").mkdir()
        (work / ".claude-plugin" / "plugin.json").write_text((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"), encoding="utf-8")
        (work / "lib").mkdir()
        (work / "lib" / "mkt_common.py").write_text((ROOT / "lib" / "mkt_common.py").read_text(encoding="utf-8"), encoding="utf-8")
        git("init", "-q", "-b", "main", cwd=work)
    if spec.get("data_repo") is False:
        return
    data = work / "data"
    data.mkdir()
    git("init", "-q", "-b", "main", cwd=data)
    git("config", "user.email", "eval@example.com", cwd=data)
    git("config", "user.name", "eval", cwd=data)
    mc.init_data_repo(data, "Asia/Tokyo", "JPY")
    context = spec.get("context", "full")
    if context != "none":
        init = ROOT / "skills" / "mkt-00-context" / "scripts" / "init_product.py"
        subprocess.run([sys.executable, str(init), "--data-repo", str(data), "--product", "demo", "--name", "Demo"], check=True, capture_output=True)
        pdir = data / "products" / "demo"
        titles = list(CONTEXT) if context == "full" else list(CONTEXT)[:3]
        for title in titles:
            mc.set_context_section(pdir, title, CONTEXT[title])
        for key, value in (spec.get("config") or {}).items():
            mc.set_config(pdir, key, value)
        for run in spec.get("runs") or []:
            mc.save_run(pdir, run["skill"], run["name"], run["data"], date=run["date"])
        for run in spec.get("today_runs") or []:
            mc.save_run(pdir, run["skill"], run["name"], run["data"])
        if spec.get("targets"):
            week_ago = (mc.now() - mc.dt.timedelta(days=7)).isoformat(timespec="seconds")
            targets = []
            for tg in spec["targets"]:
                events = [{"at": week_ago, "status": "found"}]
                if tg["status"] == "pitched":
                    events.append({"at": week_ago, "status": "pitched", "approved": "send it"})
                    mc.append_history(pdir, "mkt-11-earned-media", {"type": "pitch", "outlet": tg["outlet"], "url": tg["url"], "approved": "send it", "status": "sent"})
                targets.append({**{k: tg.get(k, "") for k in ("outlet", "url", "type", "why", "contact")}, "deadline": None, "status": tg["status"], "events": events})
            mc.write_json(pdir / "data" / "mkt-11-earned-media" / "targets.json", targets)
        for h in spec.get("history") or []:
            mc.record_history(pdir, h["skill"], h["type"], h["status"], h.get("fields") or {})
    for rel, text in (spec.get("drafts") or {}).items():
        path = data / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git("add", "-A", cwd=data)
    git("commit", "-qm", "fixture", cwd=data)
    remote = work / "remote.git"
    git("init", "-q", "--bare", str(remote), cwd=work)
    git("remote", "add", "origin", str(remote), cwd=data)
    git("push", "-q", "-u", "origin", "main", cwd=data)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path.cwd())
