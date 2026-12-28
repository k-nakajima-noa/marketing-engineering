"""Leads, individual messages and results for outreach, with safeguards against spam.

The running list lives in data/mkt-14-outreach/leads.json.

Safeguards (enforced here, not only in instructions):
- A message must be written for its lead: drafts that are too similar (character 3-gram
  similarity >= 0.8) to another lead's draft or sent message are rejected.
- Every message must contain the sender's organisation and the opt-out sentence from
  config.json outreach_sender (needed by anti-spam laws in many countries).
- A lead gets one message unless they replied. No automatic follow-ups.
- Sending is recorded only with the user's approval text, and at most
  config.json outreach_daily_limit messages per day (set by the user; no default).

Actions:
  add      --input leads.json    [{"company": "...", "url": "https://...", "signal": "looking for an alternative to X",
                                   "signal_url": "https://...", "channel": "contact_form" | "published_email" | "other",
                                   "contact": "form URL or published address"}]   (same domain = duplicate)
  draft    --lead ID --subject "..." --body-file msg.txt
  sent     --lead ID --approved "<the user's approval in their words>"
  update   --lead ID --status replied | meeting | won | lost | no_response [--note "..."]
  report                          results by signal type

Usage: python3 outreach.py <action> --data-repo PATH --product SLUG [...]
"""

from __future__ import annotations

import argparse
import collections
import sys
import urllib.parse
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-14-outreach"
CHANNELS = {"contact_form", "published_email", "other"}
OUTCOMES = {"replied", "meeting", "won", "lost", "no_response"}
SIMILARITY_LIMIT = 0.8


def _path(pdir: Path) -> Path:
    return pdir / "data" / SKILL / "leads.json"


def load(pdir: Path) -> list[dict]:
    p = _path(pdir)
    return mc.read_state(p) if p.is_file() else []


def save(pdir: Path, leads: list[dict]) -> None:
    mc.write_json(_path(pdir), leads)


def _domain(url: str) -> str:
    h = urllib.parse.urlsplit(url).hostname or ""
    return h[4:] if h.startswith("www.") else h


def _find(leads: list[dict], lead_id: str) -> dict:
    for lead in leads:
        if lead["id"] == lead_id:
            return lead
    raise mc.MktError(f"No lead {lead_id}")


def _event(lead: dict, status: str, **extra) -> None:
    lead["status"] = status
    lead["events"].append({"at": mc.now().isoformat(timespec="seconds"), "status": status, **extra})


def add(pdir: Path, items: object) -> dict:
    if not isinstance(items, list) or not items:
        raise mc.MktError("Nothing to add")
    leads = load(pdir)
    domains = {_domain(lead["url"]) for lead in leads}
    added = skipped = 0
    new = []
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not it.get("company") or not str(it.get("url", "")).startswith(("http://", "https://")):
            raise mc.MktError(f"Lead {i} needs company and an http(s) url")
        if not it.get("signal") or not it.get("signal_url"):
            raise mc.MktError(f"Lead {i} needs the public signal and where it was seen (signal_url)")
        if it.get("channel") not in CHANNELS or not it.get("contact"):
            raise mc.MktError(f"Lead {i}: channel must be one of {sorted(CHANNELS)} with a published contact")
        d = _domain(it["url"])
        if d in domains:
            skipped += 1
            continue
        domains.add(d)
        lead = {k: it[k] for k in ("company", "url", "signal", "signal_url", "channel", "contact")}
        lead.update({"id": f"L{len(leads) + 1:04d}", "status": "found", "events": [], "draft": None})
        _event(lead, "found")
        leads.append(lead)
        new.append({"id": lead["id"], "company": lead["company"]})
        added += 1
    save(pdir, leads)
    return {"added": added, "skipped_duplicates": skipped, "leads": new}


def draft(pdir: Path, lead_id: str, subject: str, body: str) -> dict:
    cfg = mc.load_config(pdir)
    sender = cfg.get("outreach_sender") or {}
    missing = [k for k in ("name", "organization", "contact", "optout_text") if not sender.get(k)]
    if missing:
        raise mc.MktError("Set config.json outreach_sender (" + ", ".join(missing) + ") first")
    if not subject.strip() or not body.strip():
        raise mc.MktError("Subject and body are required")
    if sender["organization"] not in body or sender["optout_text"] not in body:
        raise mc.MktError("The message must name the sender's organisation and include the opt-out sentence from outreach_sender")
    leads = load(pdir)
    lead = _find(leads, lead_id)
    if lead["status"] not in ("found", "drafted"):
        raise mc.MktError(f"Lead {lead_id} is already {lead['status']}")
    for other in leads:
        if other["id"] == lead_id:
            continue
        bodies = [e["body"] for e in other["events"] if e["status"] == "sent" and e.get("body")]
        if other.get("draft"):
            bodies.append(other["draft"]["body"])
        for b in bodies:
            sim = mc.similarity(body, b)
            if sim >= SIMILARITY_LIMIT:
                raise mc.MktError(
                    f"This message is {sim:.0%} similar to one for {other['company']}. Write it for this lead's situation"
                )
    lead["draft"] = {"subject": subject, "body": body}
    _event(lead, "drafted")
    save(pdir, leads)
    return lead


def sent(pdir: Path, lead_id: str, approved: str) -> dict:
    if not approved.strip():
        raise mc.MktError("--approved must quote what the user approved")
    limit = mc.load_config(pdir).get("outreach_daily_limit")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise mc.MktError("Set config.json outreach_daily_limit (a whole number chosen by the user) before sending")
    leads = load(pdir)
    lead = _find(leads, lead_id)
    if lead["status"] != "drafted" or not lead.get("draft"):
        raise mc.MktError(f"Lead {lead_id} has no approved draft to send (status {lead['status']})")
    today = mc.today_str()
    sent_today = sum(1 for x in leads for e in x["events"] if e["status"] == "sent" and e["at"][:10] == today)
    if sent_today >= limit:
        raise mc.MktError(f"The daily limit of {limit} messages is reached")
    _event(lead, "sent", approved=approved, subject=lead["draft"]["subject"], body=lead["draft"]["body"])
    save(pdir, leads)
    mc.append_history(pdir, SKILL, {"type": "outreach_sent", "lead": lead_id, "company": lead["company"], "approved": approved, "status": "sent"})
    return lead


def update(pdir: Path, lead_id: str, status: str, note: str) -> dict:
    if status not in OUTCOMES:
        raise mc.MktError(f"status must be one of {sorted(OUTCOMES)}")
    leads = load(pdir)
    lead = _find(leads, lead_id)
    if lead["status"] in ("found", "drafted"):
        raise mc.MktError("Only contacted leads can get an outcome")
    _event(lead, status, note=note)
    if status == "replied":
        lead["draft"] = None  # a reply allows one new, individually written message
    save(pdir, leads)
    return lead


def report(pdir: Path) -> dict:
    leads = load(pdir)
    contacted = [x for x in leads if any(e["status"] == "sent" for e in x["events"])]
    by_signal: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for x in contacted:
        reached = {e["status"] for e in x["events"]}
        c = by_signal[x["signal"]]
        c["sent"] += 1
        for s in ("replied", "meeting", "won"):
            c[s] += 1 if s in reached else 0
    return {
        "leads": len(leads),
        "contacted": len(contacted),
        "by_signal": {k: dict(v) for k, v in sorted(by_signal.items(), key=lambda kv: -kv[1]["sent"])},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["add", "draft", "sent", "update", "report"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--input")
    ap.add_argument("--lead")
    ap.add_argument("--subject", default="")
    ap.add_argument("--body-file")
    ap.add_argument("--approved", default="")
    ap.add_argument("--status")
    ap.add_argument("--note", default="")
    args = ap.parse_args()
    try:
        pdir = mc.require_product(args.data_repo, args.product)
        if args.action == "add":
            if not args.input:
                raise mc.MktError("add needs --input")
            r = add(pdir, mc.read_input(args.input))
            print(f"Added {r['added']}, skipped {r['skipped_duplicates']} duplicates")
            for lead in r["leads"]:
                print(f"- {lead['id']}: {lead['company']}")  # the ID that draft, sent and update take
        elif args.action == "draft":
            if not args.lead or not args.body_file:
                raise mc.MktError("draft needs --lead, --subject and --body-file")
            body_path = Path(args.body_file)
            if not body_path.is_file():
                raise mc.MktError(f"Body file not found: {body_path}")
            lead = draft(pdir, args.lead, args.subject, body_path.read_text(encoding="utf-8"))
            print(f"Draft saved for {lead['company']} ({lead['id']}); show it to the user for approval")
        elif args.action == "sent":
            if not args.lead:
                raise mc.MktError("sent needs --lead")
            lead = sent(pdir, args.lead, args.approved)
            print(f"Recorded as sent: {lead['company']}")
        elif args.action == "update":
            if not args.lead or not args.status:
                raise mc.MktError("update needs --lead and --status")
            lead = update(pdir, args.lead, args.status, args.note)
            print(f"{lead['company']}: {lead['status']}")
        else:
            r = report(pdir)
            print(f"{r['leads']} leads, {r['contacted']} contacted")
            for sig, c in r["by_signal"].items():
                print(f"- {sig}: sent {c['sent']}, replied {c['replied']}, meetings {c['meeting']}, won {c['won']}")
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
