"""Pause or resume existing Meta ads after the user approved the swap in chat.

Only the status of existing ads changes (PAUSED or ACTIVE). Budgets, bids and targeting
are never touched, so the swap does not raise spending. Resuming an ad makes it spend
within its ad set's existing budget.

Each change must be confirmed by Meta ("success": true); then the ad's delivery status
(effective_status, which includes a paused ad set or campaign above it) is read and printed,
so an ad that was set to ACTIVE but does not deliver is visible. Every change is recorded in
history/mkt-04-ad-rotation.jsonl.

Usage:
  python3 set_meta_ad_status.py --data-repo PATH --product SLUG --api-version v25.0 \
      --pause 111,222 [--resume 333] --approved "<what the user approved, in their words>"
Needs META_ACCESS_TOKEN (or a network secret) with ads_management, and graph.facebook.com allowed.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parents[2] / "lib"):
    if (_p / "mkt_common.py").is_file():
        sys.path.insert(0, str(_p))
        break
import mkt_common as mc  # noqa: E402

SKILL = "mkt-04-ad-rotation"


def _ids(text: str) -> list[str]:
    ids = [x.strip() for x in (text or "").split(",") if x.strip()]
    for i in ids:
        if not re.fullmatch(r"\d+", i):
            raise mc.MktError(f"Not an ad ID: {i}")
    return ids


def apply(
    data_repo: str, product: str, api_version: str, pause: list[str], resume: list[str], approved: str, http=mc.http_json
) -> list[dict]:
    pdir = mc.require_product(data_repo, product)
    if not re.fullmatch(r"v\d+\.\d+", api_version):
        raise mc.MktError("--api-version must look like v25.0")
    if not approved.strip():
        raise mc.MktError("--approved must quote what the user approved")
    if not pause and not resume:
        raise mc.MktError("Nothing to change")
    if set(pause) & set(resume):
        raise mc.MktError("The same ad cannot be paused and resumed")
    done = []
    try:
        for status, ids in (("PAUSED", pause), ("ACTIVE", resume)):
            for aid in ids:
                resp = http("POST", f"https://graph.facebook.com/{api_version}/{aid}", headers=mc.meta_auth(), params={"status": status})
                if not (isinstance(resp, dict) and resp.get("success") is True):
                    raise mc.MktError(f"Meta did not confirm the change of ad {aid} (answer: {str(resp)[:200]})")
                now_ = http("GET", f"https://graph.facebook.com/{api_version}/{aid}", headers=mc.meta_auth(),
                            params={"fields": "status,effective_status"}) or {}
                done.append({"ad_id": aid, "status": status, "effective_status": now_.get("effective_status")})
    finally:
        if done:
            mc.append_history(pdir, SKILL, {"type": "status_change", "changes": done, "approved": approved, "status": "applied"})
    return done


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--api-version", required=True)
    ap.add_argument("--pause", default="")
    ap.add_argument("--resume", default="")
    ap.add_argument("--approved", required=True)
    args = ap.parse_args()
    try:
        done = apply(args.data_repo, args.product, args.api_version, _ids(args.pause), _ids(args.resume), args.approved)
    except mc.MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    for d in done:
        eff = d["effective_status"]
        note = "" if eff == d["status"] else f" (delivery status {eff}: {'a paused ad set or campaign above it stops delivery' if eff in ('ADSET_PAUSED', 'CAMPAIGN_PAUSED') else 'check it in Ads Manager'})"
        print(f"{d['ad_id']}: {d['status']}{note}")


if __name__ == "__main__":
    main()
