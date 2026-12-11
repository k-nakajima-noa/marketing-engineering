"""Check guidance rules and size who each rule would reach, from an event log.

Rules (--rules), kept in the product repository next to the code that sends the guidance:
{
  "events": ["sign_up", "settings_completed", "first_project", "invite_sent"],
  "rules": [
    {"id": "finish-setup", "after": "sign_up", "missing": ["settings_completed"], "wait_days": 2,
     "channel": "email" | "in_app" | "push", "message": "template id or file", "max_per_user": 1},
    ...
  ]
}
Checks: every event a rule uses is declared, ids are unique, wait_days >= 0, max_per_user >= 1,
the channel is known, and no two rules with the same trigger and missing events overlap
(the same person would get two messages for the same reason).

Event log (--events, optional): pseudonymous events exported from the product
  [{"user": "hashed id", "event": "sign_up", "at": "2026-11-02T10:00:00Z"}, ...]
For each rule: how many users did "after" at least wait_days before --as-of and have none of
the "missing" events since. Only counts are saved, never user ids.

Output: data/mkt-15-lifecycle/<date>/lifecycle.json

Usage: python3 lifecycle.py --data-repo PATH --product SLUG --rules rules.json [--events events.json] [--as-of YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-15-lifecycle"
CHANNELS = {"email", "in_app", "push"}


def check_rules(spec: object) -> list[dict]:
    if not isinstance(spec, dict):
        raise mc.MktError("The rules file must be an object")
    events = spec.get("events")
    rules = spec.get("rules")
    if not isinstance(events, list) or not events or not all(isinstance(e, str) and e for e in events):
        raise mc.MktError("'events' must list the event names")
    if not isinstance(rules, list) or not rules:
        raise mc.MktError("'rules' must not be empty")
    declared = set(events)
    seen_ids: set[str] = set()
    seen_triggers: dict[tuple[str, frozenset[str]], str] = {}
    for i, r in enumerate(rules):
        if not isinstance(r, dict) or not r.get("id"):
            raise mc.MktError(f"Rule {i} has no id")
        rid = r["id"]
        if rid in seen_ids:
            raise mc.MktError(f"Duplicate rule id: {rid}")
        seen_ids.add(rid)
        used = [r.get("after"), *(r.get("missing") or [])]
        unknown = [e for e in used if e not in declared]
        if unknown:
            raise mc.MktError(f"Rule {rid} uses undeclared events: {unknown}")
        if not r.get("missing"):
            raise mc.MktError(f"Rule {rid} needs at least one 'missing' event (what the person has not done yet)")
        wd, mx = r.get("wait_days"), r.get("max_per_user")
        if isinstance(wd, bool) or not isinstance(wd, int) or wd < 0:
            raise mc.MktError(f"Rule {rid}: wait_days must be a whole number >= 0")
        if isinstance(mx, bool) or not isinstance(mx, int) or mx < 1:
            raise mc.MktError(f"Rule {rid}: max_per_user must be a whole number >= 1")
        if r.get("channel") not in CHANNELS:
            raise mc.MktError(f"Rule {rid}: channel must be one of {sorted(CHANNELS)}")
        if not r.get("message"):
            raise mc.MktError(f"Rule {rid}: message is required")
        trig = (r["after"], frozenset(r["missing"]))
        if trig in seen_triggers:
            raise mc.MktError(f"Rules {seen_triggers[trig]} and {rid} fire for the same reason; merge them")
        seen_triggers[trig] = rid
    return rules


def _ts(v: object, i: int) -> dt.datetime:
    try:
        t = dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError as e:
        raise mc.MktError(f"Event {i}: 'at' is not an ISO timestamp") from e
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def size(rules: list[dict], log: object, as_of: str) -> list[dict]:
    if not isinstance(log, list):
        raise mc.MktError("The event log must be a list")
    end = dt.datetime.combine(mc.parse_date(as_of, "as_of"), dt.time.max, tzinfo=dt.timezone.utc)
    per_user: dict[str, dict[str, list[dt.datetime]]] = {}
    for i, e in enumerate(log):
        if not isinstance(e, dict) or not e.get("user") or not e.get("event"):
            raise mc.MktError(f"Event {i} needs user and event")
        t = _ts(e.get("at"), i)
        if t <= end:
            per_user.setdefault(str(e["user"]), {}).setdefault(e["event"], []).append(t)
    out = []
    for r in rules:
        cutoff = end - dt.timedelta(days=r["wait_days"])
        eligible = 0
        triggered = 0
        for evs in per_user.values():
            starts = [t for t in evs.get(r["after"], []) if t <= cutoff]
            if not starts:
                continue
            triggered += 1
            first = min(starts)
            if not any(t >= first for m in r["missing"] for t in evs.get(m, [])):
                eligible += 1
        out.append({"rule": r["id"], "did_trigger": triggered, "would_receive": eligible, "share": eligible / triggered if triggered else None})
    return out


def run(data_repo: str, product: str, rules_path: str, events_path: str | None, as_of: str | None) -> dict:
    pdir = mc.require_product(data_repo, product)
    rules = check_rules(mc.read_input(rules_path))
    result: dict = {"rules": [r["id"] for r in rules], "sizes": None}
    if events_path:
        result["as_of"] = as_of or mc.today_str()
        result["sizes"] = size(rules, mc.read_input(events_path), result["as_of"])
    mc.save_run(pdir, SKILL, "lifecycle", result)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--events")
    ap.add_argument("--as-of")
    args = ap.parse_args()
    try:
        r = run(args.data_repo, args.product, args.rules, args.events, args.as_of)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    print(f"{len(r['rules'])} rules are valid")
    for s in r["sizes"] or []:
        share = "-" if s["share"] is None else f"{s['share']:.0%}"
        print(f"- {s['rule']}: {s['would_receive']} of {s['did_trigger']} users would receive it ({share})")


if __name__ == "__main__":
    main()
