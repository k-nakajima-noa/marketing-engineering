"""Shared library for the mkt-* skills.

The single source of truth is lib/mkt_common.py in the marketing-engineering
repository. tools/sync.py copies it into every skill's scripts/ folder so each
skill stays self-contained. Do not edit the copies.

What it provides:
- The data repository (a separate, private repository) and per-product folders
- Saved runs, history records, config.json checks and saving to git
- Default periods computed in the data repository's time zone
- A spending cap that is 0 by default; paid calls need an explicit user grant
- A one-sided two-proportion test
- Text normalisation, similarity and clustering (works for Japanese too)
- HTTP helpers (with retries), public web page fetching that respects robots.txt,
  and Google Search Console / GA4 / X API calls

Only the Python standard library is used.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import difflib
import hashlib
import html.parser
import json
import math
import os
import re
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
DATA_REPO_MARKER = "mkt-data.json"
UNFILLED = "(not filled in)"

_timezone: dt.tzinfo = dt.timezone.utc


class MktError(Exception):
    """A state in which the skill cannot continue. The message is safe to show to the user."""


class BudgetExceeded(MktError):
    """A paid call without a grant, or one that would exceed the granted amount."""


class UnknownPrice(MktError):
    """A paid call whose unit price or price source is unknown. It is never made."""


# ---------------------------------------------------------------------------
# Time and JSON
# ---------------------------------------------------------------------------


def set_timezone(name: str | None) -> None:
    """Use an IANA time zone (e.g. "Asia/Tokyo") for dates. None or "" means UTC."""
    global _timezone
    if not name:
        _timezone = dt.timezone.utc
        return
    try:
        from zoneinfo import ZoneInfo

        _timezone = ZoneInfo(name)
    except (KeyError, ValueError) as e:  # ZoneInfoNotFoundError is a KeyError
        raise MktError(f"Unknown time zone: {name}") from e


def now() -> dt.datetime:
    return dt.datetime.now(_timezone)


def today_str() -> str:
    return now().date().isoformat()


def read_json(path: Path | str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path | str, data: Any) -> Path:
    """Write via a temporary file and rename, so an interrupted run never leaves a broken file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def read_state(path: Path | str) -> Any:
    """Read a JSON file the skills maintain; a broken file stops with a clear message."""
    try:
        return read_json(path)
    except json.JSONDecodeError as e:
        raise MktError(f"{path} is not valid JSON; fix or restore it from git ({e})") from e


def read_input(path: Path | str) -> Any:
    """Read an input JSON file and fail with a clear message if it is missing or broken."""
    p = Path(path)
    if not p.is_file():
        raise MktError(f"Input file not found: {p}")
    try:
        return read_json(p)
    except json.JSONDecodeError as e:
        raise MktError(f"Input file is not valid JSON: {p} ({e})") from e


def read_csv_rows(path: Path | str) -> list[dict[str, str]]:
    """Rows of a CSV export as dictionaries keyed by the header. Reads UTF-8 (with or without BOM)
    and, failing that, Shift_JIS (cp932), the encoding of many Japanese exports."""
    import csv
    import io

    p = Path(path)
    if not p.is_file():
        raise MktError(f"CSV file not found: {p}")
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MktError(f"{p} is neither UTF-8 nor Shift_JIS; export it again as UTF-8 CSV")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise MktError(f"{p} has no data rows")
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows]


def parse_number(text: Any, label: str) -> float:
    """A number as exports write it: "1,234", "¥1,234", "$12.50", "12.3%" (-> 12.3), "" (-> 0)."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return float(text)
    s = re.sub(r"[,\s¥$€£%]", "", str(text or ""))
    if s in ("", "-", "--"):
        return 0.0
    try:
        return float(s)
    except ValueError as e:
        raise MktError(f"{label} is not a number: {text}") from e


def csv_column(row: dict[str, str], column: str, label: str) -> str:
    if column not in row:
        raise MktError(f"Column '{column}' ({label}) is not in the CSV. Columns: {', '.join(row)}")
    return row[column]


def parse_date(value: Any, label: str) -> dt.date:
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError) as e:
        raise MktError(f"{label} is not a valid date (YYYY-MM-DD): {value}") from e


def parse_range(text: str) -> tuple[str, str]:
    """Parse "YYYY-MM-DD:YYYY-MM-DD"."""
    parts = (text or "").split(":")
    if len(parts) != 2:
        raise MktError(f"A period must look like YYYY-MM-DD:YYYY-MM-DD: {text}")
    a, b = (parse_date(p, "period").isoformat() for p in parts)
    if a > b:
        raise MktError(f"The period starts after it ends: {text}")
    return a, b


def range_days(text: str) -> int:
    """Number of days in "YYYY-MM-DD:YYYY-MM-DD" (or "YYYY-MM-DD..YYYY-MM-DD"), both ends included."""
    a, b = parse_range(text.replace("..", ":"))
    return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days + 1


# ---------------------------------------------------------------------------
# Default periods (dates in the data repository's time zone)
# ---------------------------------------------------------------------------
#
# The skills compare periods with fixed rules (for example "the last 28 days that
# Search Console has data for, against the 28 days before"). These helpers compute
# them so that the rule is applied the same way every time.


def _today(today: str | None) -> dt.date:
    return parse_date(today or today_str(), "today")


def trailing_range(days: int, end_days_ago: int, *, today: str | None = None) -> str:
    """The `days` days that end `end_days_ago` days before today, as "YYYY-MM-DD:YYYY-MM-DD"."""
    if days < 1 or end_days_ago < 0:
        raise MktError("A period needs at least one day and cannot end in the future")
    end = _today(today) - dt.timedelta(days=end_days_ago)
    start = end - dt.timedelta(days=days - 1)
    return f"{start.isoformat()}:{end.isoformat()}"


def preceding_range(period: str, days: int | None = None) -> str:
    """The period of the same length (or `days` days) that ends the day before `period` starts."""
    a, _ = parse_range(period)
    n = days if days is not None else range_days(period)
    end = dt.date.fromisoformat(a) - dt.timedelta(days=1)
    start = end - dt.timedelta(days=n - 1)
    return f"{start.isoformat()}:{end.isoformat()}"


def shift_range(period: str, days: int) -> str:
    """The same period moved `days` days back (364 keeps the weekdays for a year-ago comparison)."""
    a, b = parse_range(period)
    move = dt.timedelta(days=days)
    return f"{(dt.date.fromisoformat(a) - move).isoformat()}:{(dt.date.fromisoformat(b) - move).isoformat()}"


def month_range(months_ago: int, *, today: str | None = None) -> str:
    """A full calendar month: 1 = last month, 2 = the month before."""
    if months_ago < 1:
        raise MktError("Only full months that have ended can be used")
    first = _today(today).replace(day=1)
    for _ in range(months_ago):
        first = (first - dt.timedelta(days=1)).replace(day=1)
    nxt = (first + dt.timedelta(days=32)).replace(day=1)
    return f"{first.isoformat()}:{(nxt - dt.timedelta(days=1)).isoformat()}"


# Search Console data arrives with a delay of a few days, GA4 within about a day.
GSC_DELAY_DAYS = 3
GA4_DELAY_DAYS = 1


# ---------------------------------------------------------------------------
# Data repository and products
# ---------------------------------------------------------------------------
#
# Data (competitor snapshots, your own metrics, spending records, history) must
# never be written into the public code repository. It lives in a separate
# private repository that holds a marker file, mkt-data.json, at its root.


def _looks_like_code_repo(path: Path) -> bool:
    return (path / "lib" / "mkt_common.py").is_file() or (path / ".claude-plugin" / "plugin.json").is_file()


def init_data_repo(path: Path | str, timezone: str | None = None, currency: str = "USD") -> Path:
    """Mark a folder (a clone of a private repository) as the data repository."""
    root = Path(path)
    if not root.is_dir():
        raise MktError(f"Folder not found: {root}")
    if _looks_like_code_repo(root):
        raise MktError("This folder is the skills code repository. Use a separate private repository for data")
    if not CURRENCY_RE.match(currency or ""):
        raise MktError("Currency must be a three-letter ISO code such as USD or JPY")
    set_timezone(timezone)
    marker = root / DATA_REPO_MARKER
    if marker.exists():
        raise MktError(f"{DATA_REPO_MARKER} already exists in {root}")
    write_json(
        marker,
        {"schema_version": SCHEMA_VERSION, "kind": "mkt-data-repo", "timezone": timezone or "", "currency": currency},
    )
    return marker


def require_data_repo(path: Path | str) -> dict:
    """Check that the folder is a data repository and apply its settings (time zone)."""
    root = Path(path)
    if _looks_like_code_repo(root):
        raise MktError("This is the skills code repository, not the data repository. Data must go to a separate private repository")
    marker = root / DATA_REPO_MARKER
    if not marker.is_file():
        raise MktError(f"{root} is not a data repository ({DATA_REPO_MARKER} is missing). Run mkt-00-context to set one up")
    info = read_state(marker)
    if not isinstance(info, dict) or info.get("kind") != "mkt-data-repo":
        raise MktError(f"{marker} is not a data repository marker")
    set_timezone(info.get("timezone") or os.environ.get("MKT_TIMEZONE"))
    return info


def validate_slug(slug: str) -> str:
    if not SLUG_RE.match(slug or ""):
        raise MktError(
            f"'{slug}' cannot be used as a product name. Use lowercase letters, digits and hyphens, starting with a letter or digit"
        )
    return slug


def product_dir(data_repo: Path | str, product: str) -> Path:
    return Path(data_repo) / "products" / validate_slug(product)


def require_product(data_repo: Path | str, product: str) -> Path:
    """Check that the product was set up with mkt-00-context and return its folder."""
    require_data_repo(data_repo)
    d = product_dir(data_repo, product)
    missing = [n for n in ("context.md", "budget.json") if not (d / n).is_file()]
    if missing:
        raise MktError(f"Product '{product}' has no basic information ({', '.join(missing)}). Run mkt-00-context first")
    return d


def load_config(pdir: Path) -> dict:
    path = pdir / "config.json"
    return read_state(path) if path.is_file() else {}


def save_run(pdir: Path, skill: str, name: str, data: Any, date: str | None = None) -> Path:
    """Save fetched data or results to data/<skill>/<date>/<name>.json."""
    date = parse_date(date or today_str(), "date").isoformat()
    payload = {
        "schema_version": SCHEMA_VERSION,
        "skill": skill,
        "name": name,
        "saved_at": now().isoformat(timespec="seconds"),
        "data": data,
    }
    return write_json(pdir / "data" / skill / date / f"{name}.json", payload)


def list_runs(pdir: Path, skill: str, name: str) -> list[Path]:
    """Saved runs, oldest first."""
    base = pdir / "data" / skill
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob(f"*/{name}.json") if p.is_file())


def load_run(path: Path) -> Any:
    data = read_state(path)
    if not isinstance(data, dict) or "data" not in data:
        raise MktError(f"{path} is not a saved run")
    return data["data"]


def previous_run(pdir: Path, skill: str, name: str, before_date: str | None = None) -> Any | None:
    """The latest run saved before the given date, or None."""
    before_date = before_date or today_str()
    candidates = [p for p in list_runs(pdir, skill, name) if p.parent.name < before_date]
    return load_run(candidates[-1]) if candidates else None


def append_history(pdir: Path, skill: str, entry: dict) -> Path:
    """Append one decision, change or result to history/<skill>.jsonl."""
    path = pdir / "history" / f"{skill}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"at": now().isoformat(timespec="seconds"), **entry}
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return path


def read_history(pdir: Path, skill: str) -> list[dict]:
    path = pdir / "history" / f"{skill}.jsonl"
    if not path.is_file():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise MktError(f"{path} line {n} is not valid JSON; fix or restore it from git") from e
    return out


def latest_run(pdir: Path, skill: str, name: str) -> tuple[Path, Any]:
    """The most recent saved run (today included) and its data. Stops with a clear message if there is none."""
    runs = list_runs(pdir, skill, name)
    if not runs:
        raise MktError(f"No saved '{name}' run for {skill} yet. Run the step that creates it first, or pass a file")
    return runs[-1], load_run(runs[-1])


def unwrap_run(data: Any) -> Any:
    """Accept a file saved by save_run as well as plain input: return the data inside the wrapper."""
    if isinstance(data, dict) and {"schema_version", "skill", "name", "data"} <= set(data):
        return data["data"]
    return data


def resolve_input(value: str | Path | None, pdir: Path, skill: str, default_name: str) -> tuple[str, Any]:
    """An input given as a path, as "latest" (the latest saved run named default_name) or as
    "latest:<name>" (the latest saved run with that name). None means "latest".
    Returns (where it came from, data)."""
    value = str(value) if value else "latest"
    if value == "latest" or value.startswith("latest:"):
        name = value.split(":", 1)[1] if ":" in value else default_name
        if not re.fullmatch(r"[a-z0-9_-]+", name):
            raise MktError(f"Not a saved run name: {name}")
        path, data = latest_run(pdir, skill, name)
        return str(path), data
    return value, unwrap_run(read_input(value))


HISTORY_STATUSES = ("pending_approval", "approved", "rejected", "applied", "sent", "recorded")
SKILL_RE = re.compile(r"^mkt-\d{2}-[a-z0-9-]+$")


def record_history(pdir: Path, skill: str, entry_type: str, status: str, fields: dict) -> dict:
    """Validate and append one history entry (analysis, proposal, decision, result...)."""
    if not SKILL_RE.match(skill or ""):
        raise MktError(f"Not a skill name: {skill}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", entry_type or ""):
        raise MktError("--type must be lowercase letters, digits and _ (for example analysis, proposal, decision, result)")
    if status not in HISTORY_STATUSES:
        raise MktError(f"--status must be one of {', '.join(HISTORY_STATUSES)}")
    reserved = {"at", "type", "status"} & set(fields)
    if reserved:
        raise MktError(f"These keys are set by the command itself: {', '.join(sorted(reserved))}")
    entry = {"type": entry_type, "status": status, **fields}
    append_history(pdir, skill, entry)
    return entry


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120)
    except FileNotFoundError as e:
        raise MktError("git is not installed in this environment") from e
    except subprocess.TimeoutExpired as e:
        raise MktError(f"git {args[0]} did not finish within 120 seconds") from e


def save_data_repo(data_repo: Path | str, message: str, push: bool = True) -> str:
    """Commit every change in the data repository and push it. Returns what happened."""
    root = Path(data_repo)
    require_data_repo(root)
    if not message.strip():
        raise MktError("--message is required (what this run saved)")
    inside = _git(root, "rev-parse", "--show-toplevel")
    if inside.returncode != 0:
        raise MktError(f"{root} is not a git repository")
    if Path(inside.stdout.strip()).resolve() != root.resolve():
        raise MktError(f"--data-repo must be the top folder of the repository ({inside.stdout.strip()})")
    add = _git(root, "add", "-A")
    if add.returncode != 0:
        raise MktError(f"git add failed: {add.stderr.strip()}")
    if _git(root, "diff", "--cached", "--quiet").returncode == 0:
        result = "Nothing to commit"
    else:
        commit = _git(root, "commit", "-q", "-m", message)
        if commit.returncode != 0:
            raise MktError(f"git commit failed: {commit.stderr.strip() or commit.stdout.strip()}")
        result = "Committed"
    if push:
        if not _git(root, "remote").stdout.strip():
            raise MktError(f"{result}, but the repository has no remote to push to")
        pushed = _git(root, "push", "-q")
        if pushed.returncode != 0:
            raise MktError(f"{result}, but git push failed: {pushed.stderr.strip()}")
        result += " and pushed"
    return result


# ---------------------------------------------------------------------------
# config.json (the settings every skill reads)
# ---------------------------------------------------------------------------

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "display_name": "",
    "language": "",
    "site_url": "",
    "gsc_property": "",
    "ga4_property_id": "",
    "competitors": [],
    "social_accounts": {"x": "", "instagram": "", "tiktok": "", "youtube": ""},
    "listening_queries": [],
    "ai_search_questions": [],
    "brand_terms": [],
    "funnel_stages": [],
    "funnel_ga4_events": {},
    "cms": "",
    "cms_site_url": "",
    "crm": "",
    "payments": "",
    "outreach_sender": {"name": "", "organization": "", "contact": "", "optout_text": ""},
    "outreach_daily_limit": None,
    "lifecycle_rules_file": "",
}


def is_url(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    p = urllib.parse.urlsplit(v)
    return p.scheme in ("http", "https") and bool(p.hostname)


def _str_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def _check_competitors(v: Any) -> str:
    if not isinstance(v, list):
        return "a list of competitors"
    for i, c in enumerate(v):
        if not isinstance(c, dict) or not isinstance(c.get("name"), str) or not c["name"].strip():
            return f"competitor {i} needs a name"
        urls = c.get("urls", {})
        if not isinstance(urls, dict) or not all(isinstance(k, str) and is_url(u) for k, u in urls.items()):
            return f"competitor {c['name']}: urls must map page names to http(s) URLs"
        if not isinstance(c.get("social", {}), dict) or not _str_list(c.get("aliases", [])):
            return f"competitor {c['name']}: social must be an object and aliases a list of names"
    return ""


def _check_config_value(key: str, v: Any) -> str:
    """'' when the value is acceptable, otherwise what is expected."""
    if v in ("", [], {}, None) and key != "schema_version":
        return ""  # clearing a key is allowed
    text_keys = ("display_name", "language", "cms", "crm", "payments", "lifecycle_rules_file")
    if key in text_keys:
        return "" if isinstance(v, str) else "text"
    if key in ("site_url", "cms_site_url"):
        return "" if is_url(v) else "an http(s) URL"
    if key == "gsc_property":
        return "" if isinstance(v, str) and (v.startswith("sc-domain:") or is_url(v)) else "sc-domain:example.com or a URL prefix"
    if key == "ga4_property_id":
        return "" if isinstance(v, str) and v.isdigit() else "the numeric GA4 property ID, as text"
    if key == "competitors":
        return _check_competitors(v)
    if key == "social_accounts":
        return "" if isinstance(v, dict) and all(isinstance(x, str) for x in v.values()) else "an object of account names"
    if key in ("listening_queries", "ai_search_questions", "brand_terms"):
        return "" if _str_list(v) else "a list of non-empty texts"
    if key == "funnel_stages":
        return "" if _str_list(v) and len(v) >= 2 and len(set(v)) == len(v) else "at least two distinct stage names"
    if key == "funnel_ga4_events":
        ok = isinstance(v, dict) and all(isinstance(k, str) and isinstance(e, str) and e for k, e in v.items())
        return "" if ok else "an object of stage name -> GA4 event name"
    if key == "outreach_sender":
        fields = ("name", "organization", "contact", "optout_text")
        ok = isinstance(v, dict) and set(v) <= set(fields) and all(isinstance(v.get(f, ""), str) for f in fields)
        return "" if ok else "an object with name, organization, contact and optout_text"
    if key == "outreach_daily_limit":
        return "" if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else "a whole number of at least 1"
    return "a known key"


def set_config(pdir: Path, key: str, value: Any) -> dict:
    """Set one key of config.json after checking its shape. Unknown keys are refused (typos)."""
    if key not in DEFAULT_CONFIG or key == "schema_version":
        raise MktError(f"Unknown config key: {key}. Known keys: {', '.join(k for k in DEFAULT_CONFIG if k != 'schema_version')}")
    problem = _check_config_value(key, value)
    if problem:
        raise MktError(f"{key} must be {problem}")
    cfg = load_config(pdir)
    cfg[key] = value
    write_json(pdir / "config.json", cfg)
    return cfg


# ---------------------------------------------------------------------------
# Spending cap (0 by default)
# ---------------------------------------------------------------------------
#
# budget.json:
# {
#   "schema_version": 1,
#   "currency": "JPY",
#   "default_limit": 0,
#   "active_grant": null | {
#       "id": "...", "request": "what the user asked for", "limit": 500,
#       "fx_rate": 155.2,            # units of `currency` per 1 USD
#       "fx_source": "...", "granted_at": "...", "expires_at": null | "YYYY-MM-DD",
#       "spent": 0
#   },
#   "ledger": [ ... ]
# }
#
# A grant is created only after the user approves an amount in chat. Scripts
# reserve the cost with charge() before every paid call and stop if it would
# exceed the grant.


def new_budget(currency: str) -> dict:
    if not CURRENCY_RE.match(currency or ""):
        raise MktError("Currency must be a three-letter ISO code such as USD or JPY")
    return {"schema_version": SCHEMA_VERSION, "currency": currency, "default_limit": 0, "active_grant": None, "ledger": []}


def load_budget(pdir: Path) -> dict:
    path = pdir / "budget.json"
    if not path.is_file():
        raise MktError("budget.json is missing. Run mkt-00-context first")
    data = read_state(path)
    if not isinstance(data, dict) or data.get("default_limit", 0) != 0:
        # The default is fixed at 0. If someone changed it, block every paid call.
        raise BudgetExceeded("The default limit in budget.json is not 0. Check the file")
    return data


def _grant_expired(grant: dict, today: str) -> bool:
    exp = grant.get("expires_at")
    return isinstance(exp, str) and bool(exp) and today > exp


def grant_budget(
    pdir: Path,
    request: str,
    limit: float,
    fx_rate: float,
    fx_source: str,
    expires_at: str | None = None,
) -> dict:
    """Activate an amount the user approved. Refuses to replace an active grant."""
    if limit <= 0:
        raise MktError("The approved amount must be greater than 0")
    if fx_rate <= 0:
        raise MktError("The exchange rate must be greater than 0")
    if not request.strip() or not fx_source.strip():
        raise MktError("The request and the exchange-rate source are required")
    if expires_at is not None:
        expires_at = parse_date(expires_at, "expires_at").isoformat()
    budget = load_budget(pdir)
    today = today_str()
    current = budget.get("active_grant")
    if current and not _grant_expired(current, today):
        raise MktError("A grant is already active. Close it first with: budget close")
    grant = {
        "id": now().strftime("%Y%m%d%H%M%S"),
        "request": request,
        "limit": float(limit),
        "fx_rate": float(fx_rate),
        "fx_source": fx_source,
        "granted_at": now().isoformat(timespec="seconds"),
        "expires_at": expires_at,
        "spent": 0.0,
    }
    budget["active_grant"] = grant
    budget["ledger"].append(
        {
            "type": "grant",
            "at": grant["granted_at"],
            **{k: grant[k] for k in ("id", "request", "limit", "fx_rate", "fx_source", "expires_at")},
        }
    )
    write_json(pdir / "budget.json", budget)
    return grant


def close_budget(pdir: Path) -> dict | None:
    """Close the active grant (the limit goes back to 0). Returns the closed grant."""
    budget = load_budget(pdir)
    grant = budget.get("active_grant")
    if grant is None:
        return None
    budget["ledger"].append(
        {"type": "close", "at": now().isoformat(timespec="seconds"), "id": grant["id"], "spent": round(grant["spent"], 4)}
    )
    budget["active_grant"] = None
    write_json(pdir / "budget.json", budget)
    return grant


def charge(
    pdir: Path,
    service: str,
    units: float,
    unit_price_usd: float | None,
    price_source: str | None,
    note: str = "",
) -> float:
    """Reserve the cost of a paid call before making it. Returns the cost in the budget currency.

    Raises if there is no grant, the grant expired, the remaining amount is too
    small, or the unit price is unknown.
    """
    if unit_price_usd is None or unit_price_usd < 0 or not price_source:
        raise UnknownPrice(f"The unit price and its source for {service} are not given, so it will not be called")
    if units < 0:
        raise MktError("The number of units is negative")
    budget = load_budget(pdir)
    grant = budget.get("active_grant")
    cur = budget.get("currency", "")
    if grant is None:
        raise BudgetExceeded(f"{service} is paid and there is no approved amount, so it will not be called (limit 0)")
    if _grant_expired(grant, today_str()):
        raise BudgetExceeded(f"The grant expired on {grant['expires_at']}, so it will not be called")
    cost = units * unit_price_usd * grant["fx_rate"]
    remaining = grant["limit"] - grant["spent"]
    if cost > remaining + 1e-9:
        raise BudgetExceeded(
            f"The expected cost of {service} ({cost:.2f} {cur}) exceeds the remaining {remaining:.2f} {cur}, so it will not be called"
        )
    grant["spent"] += cost
    budget["ledger"].append(
        {
            "type": "charge",
            "at": now().isoformat(timespec="seconds"),
            "grant_id": grant["id"],
            "service": service,
            "units": units,
            "unit_price_usd": unit_price_usd,
            "price_source": price_source,
            "cost": round(cost, 6),
            "note": note,
        }
    )
    write_json(pdir / "budget.json", budget)
    return cost


def refund(pdir: Path, service: str, cost: float, note: str) -> None:
    """Return a reserved amount that was not used (failed call, fewer results than reserved)."""
    if cost <= 0:
        return
    budget = load_budget(pdir)
    grant = budget.get("active_grant")
    if grant is None:
        return
    grant["spent"] = max(0.0, grant["spent"] - cost)
    budget["ledger"].append(
        {
            "type": "refund",
            "at": now().isoformat(timespec="seconds"),
            "grant_id": grant["id"],
            "service": service,
            "cost": round(cost, 6),
            "note": note,
        }
    )
    write_json(pdir / "budget.json", budget)


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def normal_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def proportion_test(x_a: int, n_a: int, x_b: int, n_b: int, alternative: str = "less", min_n: int = 1) -> dict:
    """Two-proportion z-test with a pooled standard error.

    alternative="less":    is the rate of A lower than the rate of B?
    alternative="greater": is the rate of A higher than the rate of B?

    When the normal approximation is not appropriate (expected successes or
    failures below 5 in either group, or n < min_n) no p-value is returned and
    valid is False.
    """
    if alternative not in ("less", "greater"):
        raise ValueError("alternative must be 'less' or 'greater'")
    for x, n in ((x_a, n_a), (x_b, n_b)):
        if n < 0 or x < 0 or x > n:
            raise MktError(f"Invalid counts (successes {x} / total {n})")
    result: dict[str, Any] = {"rate_a": None, "rate_b": None, "z": None, "p_value": None, "valid": False, "reason": ""}
    if n_a == 0 or n_b == 0:
        result["reason"] = "one of the groups is empty"
        return result
    p_a, p_b = x_a / n_a, x_b / n_b
    result["rate_a"], result["rate_b"] = p_a, p_b
    if n_a < min_n or n_b < min_n:
        result["reason"] = f"fewer than {min_n} observations"
        return result
    pooled = (x_a + x_b) / (n_a + n_b)
    for n in (n_a, n_b):
        if n * pooled < 5 or n * (1 - pooled) < 5:
            result["reason"] = "expected successes or failures below 5; the normal approximation does not hold"
            return result
    se = math.sqrt(pooled * (1 - pooled) * (1 / n_a + 1 / n_b))
    z = (p_a - p_b) / se
    p = normal_cdf(z) if alternative == "less" else 1 - normal_cdf(z)
    result.update({"z": z, "p_value": p, "valid": True})
    return result


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """Remove differences in width, case, whitespace and URLs."""
    t = unicodedata.normalize("NFKC", text or "").lower()
    t = re.sub(r"https?://\S+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def char_ngrams(text: str, n: int = 3) -> set[str]:
    t = normalize_text(text).replace(" ", "")
    if len(t) < n:
        return {t} if t else set()
    return {t[i : i + n] for i in range(len(t) - n + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of character 3-grams (works without word segmentation, e.g. Japanese)."""
    return jaccard(char_ngrams(a), char_ngrams(b))


def cluster_texts(texts: Sequence[str], threshold: float = 0.45) -> list[list[int]]:
    """Greedy grouping of similar texts. Returns lists of indexes, largest group first.

    Texts that are identical after normalisation always end up in the same group.
    """
    if not 0 < threshold <= 1:
        raise MktError("The similarity threshold must be in (0, 1]")
    grams = [char_ngrams(t) for t in texts]
    norm = [normalize_text(t) for t in texts]
    clusters: list[list[int]] = []
    reps: list[int] = []
    for i in range(len(texts)):
        for ci, r in enumerate(reps):
            if norm[i] == norm[r] or jaccard(grams[i], grams[r]) >= threshold:
                clusters[ci].append(i)
                break
        else:
            clusters.append([i])
            reps.append(i)
    clusters.sort(key=lambda c: (-len(c), c[0]))
    return clusters


def text_diff(old: str, new: str) -> dict:
    """Line-based diff split into added and removed lines (blank lines ignored)."""
    old_lines = [line.rstrip() for line in (old or "").splitlines() if line.strip()]
    new_lines = [line.rstrip() for line in (new or "").splitlines() if line.strip()]
    added, removed = [], []
    for line in difflib.unified_diff(old_lines, new_lines, lineterm="", n=0):
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return {"added": added, "removed": removed, "changed": bool(added or removed)}


# ---------------------------------------------------------------------------
# HTTP and APIs
# ---------------------------------------------------------------------------
#
# Credentials come from environment variables. When a variable is not set the
# request is sent without the credential header, so that a network secret
# configured in a cloud environment can be attached by the proxy instead.
# Credentials always travel in headers, never in URLs, so they do not end up in
# "next page" links, logs or error messages. Never print credentials.


def env_token(name: str) -> str | None:
    v = os.environ.get(name, "").strip()
    return v or None


# Retries: HTTP 429 (rate limited, the request was not processed) is always retried;
# 500/502/503/504 and connection failures only for requests that are safe to repeat
# (GET, or a read-only POST such as a Search Console or GA4 report). Three retries with
# waits of 2, 4 and 8 seconds cover the short outages the APIs document, and a
# Retry-After header is honoured up to 60 seconds, so one call never waits more than
# about a minute and a half in total.
HTTP_RETRIES = 3
HTTP_BACKOFF_SECONDS = 2.0
HTTP_MAX_RETRY_AFTER = 60.0
_RETRY_STATUSES = {500, 502, 503, 504}
_sleep = time.sleep  # replaced in tests


def _retry_wait(attempt: int, retry_after: str | None) -> float:
    if retry_after:
        with contextlib.suppress(ValueError):
            return min(max(float(retry_after), 0.0), HTTP_MAX_RETRY_AFTER)
    return HTTP_BACKOFF_SECONDS * (2**attempt)


def http_json(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    params: dict | None = None,
    body: Any = None,
    timeout: float = 60,
    idempotent: bool | None = None,
) -> Any:
    """Send a JSON request and return the parsed JSON response (None for an empty body).

    idempotent: whether the request may be repeated after a server error. Defaults to
    True for GET and False otherwise; pass True for read-only POST requests.
    """
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params, doseq=True)}"
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "marketing-engineering-skills/1"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    host = urllib.parse.urlsplit(url).netloc
    safe = method.upper() == "GET" if idempotent is None else idempotent
    attempt = 0
    while True:
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
            break
        except urllib.error.HTTPError as e:
            if attempt < HTTP_RETRIES and (e.code == 429 or (safe and e.code in _RETRY_STATUSES)):
                _sleep(_retry_wait(attempt, e.headers.get("Retry-After") if e.headers else None))
                attempt += 1
                continue
            detail = " ".join(e.read()[:500].decode("utf-8", "replace").split())
            raise MktError(f"{host} returned an error (HTTP {e.code}): {detail}") from e
        except urllib.error.URLError as e:
            reason = str(e.reason)
            if "403" in reason or "407" in reason or "Tunnel" in reason:
                raise MktError(f"Connections to {host} are not allowed in this environment. Allow the domain (see README)") from e
            if safe and attempt < HTTP_RETRIES:
                _sleep(_retry_wait(attempt, None))
                attempt += 1
                continue
            raise MktError(f"Could not connect to {host}: {reason}") from e
        except OSError as e:  # timeouts and connection resets while reading
            if safe and attempt < HTTP_RETRIES:
                _sleep(_retry_wait(attempt, None))
                attempt += 1
                continue
            raise MktError(f"The connection to {host} failed: {e}") from e
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise MktError(f"The response from {host} is not JSON") from e


def bearer(token_env: str) -> dict:
    tok = env_token(token_env)
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def next_page_url(url: str | None, host: str) -> str | None:
    """A "next page" link from an API response, only if it stays on the same host over https.

    Credentials are added to every request, so a link to another host is refused
    instead of followed.
    """
    if not url:
        return None
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname != host:
        raise MktError(f"The API returned a next-page link to another host ({parts.hostname}); it was not followed")
    return url


def meta_auth() -> dict:
    """Authorization header for graph.facebook.com (Meta ads, Ad Library, Instagram via Facebook Login)."""
    return bearer("META_ACCESS_TOKEN")


_google_token_cache: dict[str, Any] = {}


def google_access_token(http_post=None) -> str | None:
    """Access token for Google APIs.

    Uses GOOGLE_ACCESS_TOKEN if set; otherwise exchanges GOOGLE_REFRESH_TOKEN with
    GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET (a refresh token cannot be a network
    secret, because the exchange sends the client secret in the request body).
    The exchanged token is reused until a minute before it expires.
    Returns None when none are set.
    """
    tok = env_token("GOOGLE_ACCESS_TOKEN")
    if tok:
        return tok
    refresh = env_token("GOOGLE_REFRESH_TOKEN")
    cid = env_token("GOOGLE_CLIENT_ID")
    secret = env_token("GOOGLE_CLIENT_SECRET")
    if not (refresh and cid and secret):
        if refresh or cid or secret:
            raise MktError("Set all three of GOOGLE_REFRESH_TOKEN, GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET")
        return None
    key = hashlib.sha256(f"{cid}\n{refresh}".encode()).hexdigest()
    cached = _google_token_cache.get(key)
    if cached and cached[1] > time.monotonic() + 60:
        return cached[0]
    form = urllib.parse.urlencode(
        {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": cid, "client_secret": secret}
    ).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        opener = http_post or urllib.request.urlopen
        with opener(req, timeout=30) as resp:
            data = json.loads(resp.read())
        token = data["access_token"]
    except urllib.error.HTTPError as e:
        reason = ""
        with contextlib.suppress(ValueError, OSError, AttributeError):
            reason = str(json.loads(e.read()).get("error", ""))
        hint = (
            " The refresh token has expired or was revoked: if the OAuth app is in Testing status, refresh tokens"
            " expire after 7 days; publish the app (In production) and create a new refresh token."
            if reason == "invalid_grant"
            else ""
        )
        raise MktError(f"Could not get a Google access token (HTTP {e.code} {reason}).{hint}") from e
    except (urllib.error.URLError, OSError, KeyError, TypeError, json.JSONDecodeError) as e:
        raise MktError("Could not get a Google access token. Check the credentials and that oauth2.googleapis.com is allowed") from e
    _google_token_cache[key] = (token, time.monotonic() + float(data.get("expires_in", 3600) or 3600))
    return token


def _google_headers() -> dict:
    tok = google_access_token()
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def gsc_query(
    site: str,
    start_date: str,
    end_date: str,
    dimensions: Sequence[str],
    *,
    row_limit: int = 25000,
    max_rows: int = 100000,
    filters: list[dict] | None = None,
    http=http_json,
) -> list[dict]:
    """Fetch Search Analytics rows from Search Console (free, subject to usage limits).

    Returns rows like {<dimension>: value, ..., clicks, impressions, ctr, position}.
    """
    start_date, end_date = parse_range(f"{start_date}:{end_date}")
    if not site:
        raise MktError("The Search Console property is not set")
    url = f"https://searchconsole.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(site, safe='')}/searchAnalytics/query"
    rows: list[dict] = []
    start_row = 0
    while len(rows) < max_rows:
        body: dict[str, Any] = {
            "startDate": start_date,
            "endDate": end_date,
            "dimensions": list(dimensions),
            "rowLimit": min(row_limit, max_rows - len(rows)),
            "startRow": start_row,
        }
        if filters:
            body["dimensionFilterGroups"] = [{"filters": filters}]
        resp = http("POST", url, headers=_google_headers(), body=body, idempotent=True) or {}
        batch = resp.get("rows", [])
        for r in batch:
            row: dict[str, Any] = dict(zip(dimensions, r.get("keys", [])))
            row.update({m: r.get(m, 0) for m in ("clicks", "impressions", "ctr", "position")})
            rows.append(row)
        if len(batch) < body["rowLimit"]:
            break
        start_row += len(batch)
    return rows


def ga4_run_report(property_id: str, body: dict, *, http=http_json) -> list[dict]:
    """Run a GA4 Data API report (free, subject to quotas). Rows become {name: value}."""
    if not re.fullmatch(r"\d+", str(property_id)):
        raise MktError("A GA4 property ID is numeric")
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"
    resp = http("POST", url, headers=_google_headers(), body=body, idempotent=True) or {}
    dims = [h["name"] for h in resp.get("dimensionHeaders", [])]
    mets = [h["name"] for h in resp.get("metricHeaders", [])]
    out = []
    for r in resp.get("rows", []):
        row: dict[str, Any] = {n: v.get("value") for n, v in zip(dims, r.get("dimensionValues", []))}
        for n, v in zip(mets, r.get("metricValues", [])):
            row[n] = _number(v.get("value"))
        out.append(row)
    return out


def _number(val: Any) -> Any:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return val
    return int(f) if f.is_integer() and "." not in str(val) and "e" not in str(val).lower() else f


def ga4_stage_users(
    property_id: str,
    start_date: str,
    end_date: str,
    stage_events: dict[str, str],
    *,
    extra_dimension: str | None = None,
    http=http_json,
) -> dict:
    """Users who triggered each stage's event, from GA4 (free).

    stage_events: {"visit": "session_start", "signup": "sign_up", ...}
    With extra_dimension (e.g. landingPagePlusQueryString or
    sessionDefaultChannelGroup) returns {value: {stage: users}}; otherwise {stage: users}.
    """
    if not stage_events:
        raise MktError("The mapping from stages to GA4 events (funnel_ga4_events) is not set")
    start_date, end_date = parse_range(f"{start_date}:{end_date}")
    events = list(dict.fromkeys(stage_events.values()))
    dims = [{"name": "eventName"}] + ([{"name": extra_dimension}] if extra_dimension else [])
    body = {
        "dateRanges": [{"startDate": start_date, "endDate": end_date}],
        "dimensions": dims,
        "metrics": [{"name": "totalUsers"}],
        "dimensionFilter": {"filter": {"fieldName": "eventName", "inListFilter": {"values": events}}},
        "limit": 100000,
    }
    rows = ga4_run_report(property_id, body, http=http)
    by_key: dict[str, dict[str, int]] = {}
    for r in rows:
        key = r.get(extra_dimension, "") if extra_dimension else ""
        by_key.setdefault(key, {})[r["eventName"]] = int(r.get("totalUsers") or 0)

    def to_stages(ev_counts: dict[str, int]) -> dict[str, int]:
        return {stage: ev_counts.get(ev, 0) for stage, ev in stage_events.items()}

    if extra_dimension:
        return {k: to_stages(v) for k, v in by_key.items()}
    return to_stages(by_key.get("", {}))


def page_sizes(total: int, min_size: int, max_size: int) -> list[int]:
    """Split total into pages of min_size..max_size (the last page is never below min_size)."""
    sizes = []
    remaining = total
    while remaining > 0:
        s = max(min_size, min(max_size, remaining))
        sizes.append(s)
        remaining -= s
    return sizes


def x_recent_search(
    pdir: Path,
    query: str,
    max_posts: int,
    unit_price_usd: float | None,
    price_source: str | None,
    *,
    http=http_json,
) -> list[dict]:
    """X API recent search (paid per post returned).

    The API returns 10-100 posts per request, so page sizes are decided first and
    their total (the most that can be billed) is reserved before the first call.
    The difference to what was actually returned is refunded.
    """
    if not (1 <= max_posts <= 10000):
        raise MktError("The number of posts must be between 1 and 10000")
    sizes = page_sizes(max_posts, 10, 100)
    billable = sum(sizes)
    reserved = charge(pdir, "X API recent search", billable, unit_price_usd, price_source, note=query)
    fetched: list[dict] = []
    next_token = None
    try:
        for size in sizes:
            params = {"query": query, "max_results": size, "tweet.fields": "created_at,public_metrics,lang,author_id"}
            if next_token:
                params["next_token"] = next_token
            resp = http("GET", "https://api.x.com/2/tweets/search/recent", headers=bearer("X_BEARER_TOKEN"), params=params) or {}
            fetched.extend(resp.get("data", []))
            next_token = (resp.get("meta") or {}).get("next_token")
            if not next_token:
                break
    finally:
        got = min(len(fetched), billable)
        refund(pdir, "X API recent search", reserved * (billable - got) / billable, note=f"reserved {billable}, received {got}")
    return fetched[:max_posts]


# ---------------------------------------------------------------------------
# Public web pages (competitor pages, search results, your own site)
# ---------------------------------------------------------------------------
#
# Only public pages are read, one at a time, with at least PAGE_DELAY_SECONDS between
# requests to the same host, and never when the site's robots.txt disallows it. In
# environments where the shell cannot reach the site (an allowlist), the fetch fails
# with a clear reason and the skill falls back to Claude's web fetch tool.

PAGE_USER_AGENT = "marketing-engineering-skills/1 (+https://github.com/k-nakajima-noa/marketing-engineering)"
PAGE_DELAY_SECONDS = 1.0  # a person-paced interval between two requests to the same host
PAGE_MAX_BYTES = 5_000_000  # larger responses are not pages worth comparing
PAGE_TIMEOUT_SECONDS = 30
_last_request_at: dict[str, float] = {}
_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def _wait_for_host(host: str) -> None:
    last = _last_request_at.get(host)
    if last is not None:
        wait = PAGE_DELAY_SECONDS - (time.monotonic() - last)
        if wait > 0:
            _sleep(wait)
    _last_request_at[host] = time.monotonic()


def _open(url: str, opener=None):
    req = urllib.request.Request(url, headers={"User-Agent": PAGE_USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5"})
    return (opener or urllib.request.urlopen)(req, timeout=PAGE_TIMEOUT_SECONDS)


def robots_allowed(url: str, opener=None) -> bool:
    """Whether robots.txt lets this user agent read the URL. A missing robots.txt (404) allows everything."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots_cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            _wait_for_host(parts.netloc)
            with _open(base + "/robots.txt", opener) as resp:
                rp.parse(resp.read(PAGE_MAX_BYTES).decode("utf-8", "replace").splitlines())
            _robots_cache[base] = rp
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                rp.disallow_all = True  # the convention robotparser itself follows
                _robots_cache[base] = rp
            elif 400 <= e.code < 500:
                _robots_cache[base] = None  # no robots.txt: everything is allowed
            else:
                raise MktError(f"Could not read {base}/robots.txt (HTTP {e.code}); not fetching the page") from e
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise MktError(f"Could not reach {parts.netloc} from this environment ({reason})") from e
    rp_or_none = _robots_cache[base]
    return True if rp_or_none is None else rp_or_none.can_fetch(PAGE_USER_AGENT, url)


def fetch_page(url: str, opener=None) -> dict:
    """Fetch one public page. Returns {"url", "final_url", "status", "html"}; raises MktError with the reason."""
    if not is_url(url):
        raise MktError(f"Not an http(s) URL: {url}")
    if not robots_allowed(url, opener):
        raise MktError(f"robots.txt of {urllib.parse.urlsplit(url).netloc} does not allow fetching this page")
    _wait_for_host(urllib.parse.urlsplit(url).netloc)
    try:
        with _open(url, opener) as resp:
            raw = resp.read(PAGE_MAX_BYTES + 1)
            status = getattr(resp, "status", 200)
            final_url = resp.geturl() if hasattr(resp, "geturl") else url
            ctype = resp.headers.get("Content-Type", "") if getattr(resp, "headers", None) else ""
    except urllib.error.HTTPError as e:
        raise MktError(f"HTTP {e.code}") from e
    except (urllib.error.URLError, OSError) as e:
        raise MktError(f"could not connect ({getattr(e, 'reason', e)})") from e
    if len(raw) > PAGE_MAX_BYTES:
        raise MktError(f"larger than {PAGE_MAX_BYTES} bytes")
    if ctype and "html" not in ctype and "xml" not in ctype and "text" not in ctype:
        raise MktError(f"not a web page ({ctype})")
    m = re.search(r"charset=([\w-]+)", ctype or "") or re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', raw[:4096], re.I)
    charset = m.group(1) if m else "utf-8"
    if isinstance(charset, bytes):
        charset = charset.decode("ascii", "replace")
    try:
        text = raw.decode(charset, "replace")
    except LookupError:
        text = raw.decode("utf-8", "replace")
    return {"url": url, "final_url": final_url, "status": status, "html": text}


class _PageParser(html.parser.HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "template", "svg", "head"})
    BLOCK = frozenset({"p", "div", "li", "tr", "br", "section", "article", "header", "footer", "h1", "h2", "h3", "h4", "h5", "h6",
                       "table", "ul", "ol", "dd", "dt", "blockquote", "pre", "main", "nav", "aside", "form", "figcaption"})
    HEADINGS = frozenset({"h1", "h2", "h3"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title: list[str] = []
        self.headings: list[str] = []
        self._skip = 0
        self._in_title = False
        self._heading: str | None = None
        self._heading_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "title":
            self._in_title = True
        if tag in self.SKIP:
            self._skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag in self.HEADINGS and not self._skip:
            self._heading, self._heading_text = tag, []

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag == self._heading:
            text = " ".join("".join(self._heading_text).split())
            if text:
                self.headings.append(f"{tag.upper()} {text}")
            self._heading = None

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title.append(data)
        if self._skip:
            return
        self.parts.append(data)
        if self._heading:
            self._heading_text.append(data)


def parse_page(html_text: str) -> dict:
    """The visible text (one line per block), the title and the h1-h3 headings of an HTML page."""
    p = _PageParser()
    p.feed(html_text or "")
    p.close()
    lines = [" ".join(line.split()) for line in "".join(p.parts).splitlines()]
    return {"title": " ".join("".join(p.title).split()), "headings": p.headings, "text": "\n".join(line for line in lines if line)}


def url_status(url: str, opener=None) -> dict:
    """Status of a URL as a visitor would see it: {"status", "final_url", "redirected"} or {"error"}."""
    try:
        page = fetch_page(url, opener)
    except MktError as e:
        m = re.match(r"HTTP (\d+)", str(e))
        return {"status": int(m.group(1))} if m else {"error": str(e)}
    final = page["final_url"]
    return {"status": page["status"], "final_url": final, "redirected": final.rstrip("/") != url.rstrip("/")}


def normalize_url(url: str) -> str:
    """Compare URLs the way a site serves them: lowercase scheme and host, no fragment, no trailing slash
    (except the root). The query is kept because it can select different content."""
    p = urllib.parse.urlsplit((url or "").strip())
    path = p.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((p.scheme.lower(), (p.netloc or "").lower(), path, p.query, ""))


# ---------------------------------------------------------------------------
# Basic-information checks
# ---------------------------------------------------------------------------


def unfilled_sections(context_text: str) -> list[str]:
    """Headings in context.md whose body is empty or still the placeholder."""
    missing = []
    for m in re.finditer(r"^## (.+?)\n(.*?)(?=^## |\Z)", context_text, flags=re.S | re.M):
        title, body = m.group(1).strip(), m.group(2)
        body = re.sub(r"<!--.*?-->", "", body, flags=re.S).strip()
        if not body or body == UNFILLED:
            missing.append(title)
    return missing


def missing_config(config: dict, keys: Sequence[str]) -> list[str]:
    """Keys of config.json that are unset (empty string, list, dict or missing). Dots address nested keys."""
    missing = []
    for key in keys:
        cur: Any = config
        for part in key.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if cur in (None, "", [], {}):
            missing.append(key)
    return missing


def check_context(data_repo: Path | str, product: str, require: Sequence[str] = ()) -> dict:
    pdir = require_product(data_repo, product)
    ctx = (pdir / "context.md").read_text(encoding="utf-8")
    return {"sections": unfilled_sections(ctx), "config": missing_config(load_config(pdir), require)}


def budget_summary(budget: dict) -> str:
    g = budget.get("active_grant")
    cur = budget.get("currency", "")
    if not g:
        return f"No active grant (limit 0 {cur})"
    exp = g.get("expires_at") or "until this request is finished"
    return (
        f"Active grant: {g['request']} / limit {g['limit']:.2f} {cur} / spent {g['spent']:.2f} {cur} / "
        f"remaining {g['limit'] - g['spent']:.2f} {cur} / expires {exp} / 1 USD = {g['fx_rate']} {cur} ({g['fx_source']})"
    )


# ---------------------------------------------------------------------------
# Credentials overview and connection probes (values are never printed)
# ---------------------------------------------------------------------------

# service: (environment variables, network secret host and header, probe available)
CREDENTIALS: dict[str, dict[str, Any]] = {
    "google": {
        "label": "Search Console / GA4 / Google Ads (OAuth)",
        "env": ["GOOGLE_REFRESH_TOKEN", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"],
        "secret": None,
        "note": "Environment variables only: the token exchange sends the client secret in the body",
    },
    "google-ads": {
        "label": "Google Ads developer token",
        "env": ["GOOGLE_ADS_DEVELOPER_TOKEN"],
        "secret": "googleads.googleapis.com, header developer-token, no prefix",
        "note": "",
    },
    "youtube": {
        "label": "YouTube Data API",
        "env": ["YOUTUBE_API_KEY"],
        "secret": "www.googleapis.com, header x-goog-api-key, no prefix",
        "note": "",
    },
    "meta": {
        "label": "Meta ads, Ad Library, Instagram (Facebook Login)",
        "env": ["META_ACCESS_TOKEN", "IG_ACCESS_TOKEN"],
        "secret": "graph.facebook.com, header Authorization, prefix Bearer",
        "note": "",
    },
    "instagram-login": {
        "label": "Instagram (Instagram Login, graph.instagram.com)",
        "env": ["IG_ACCESS_TOKEN"],
        "secret": None,
        "note": "Environment variable only: this host takes the token as a query parameter",
    },
    "x": {
        "label": "X API (paid)",
        "env": ["X_BEARER_TOKEN"],
        "secret": "api.x.com, header Authorization, prefix Bearer",
        "note": "Not probed: every read is billed",
    },
    "openai": {
        "label": "OpenAI (paid)",
        "env": ["OPENAI_API_KEY"],
        "secret": "api.openai.com, header Authorization, prefix Bearer",
        "note": "",
    },
    "perplexity": {
        "label": "Perplexity (paid)",
        "env": ["PERPLEXITY_API_KEY"],
        "secret": "api.perplexity.ai, header Authorization, prefix Bearer",
        "note": "Not probed: no free endpoint",
    },
    "wordpress": {
        "label": "WordPress (application password)",
        "env": ["WP_USER", "WP_APP_PASSWORD"],
        "secret": "<your site host>, type username and password",
        "note": "",
    },
}


def credentials_overview() -> list[dict]:
    """Which credential variables are set. Only names and set/unset are returned."""
    out = []
    for name, c in CREDENTIALS.items():
        out.append(
            {
                "service": name,
                "label": c["label"],
                "set": [v for v in c["env"] if env_token(v)],
                "unset": [v for v in c["env"] if not env_token(v)],
                "secret": c["secret"],
                "note": c["note"],
            }
        )
    return out


PROBE_DEFAULT = ["google", "youtube", "meta", "openai"]


def probe(
    service: str,
    *,
    wp_site: str | None = None,
    google_ads_version: str | None = None,
    ga4_property: str | None = None,
    http=http_json,
) -> str:
    """Make one free, read-only request to see whether the credentials work.

    Works the same whether the credential comes from an environment variable or a
    network secret. Returns a short description; raises MktError on failure. Never
    returns response content beyond counts.
    """
    if service == "google":
        headers = _google_headers()
        if not headers:
            raise MktError("Google OAuth credentials are not set")
        resp = http("GET", "https://searchconsole.googleapis.com/webmasters/v3/sites", headers=headers) or {}
        result = f"Search Console: {len(resp.get('siteEntry', []))} properties visible"
        if ga4_property:
            if not re.fullmatch(r"\d+", ga4_property):
                raise MktError("A GA4 property ID is numeric")
            meta = http("GET", f"https://analyticsdata.googleapis.com/v1beta/properties/{ga4_property}/metadata", headers=headers) or {}
            result += f"; GA4: {len(meta.get('metrics', []))} metrics available"
        return result
    if service == "google-ads":
        if not google_ads_version or not re.fullmatch(r"v\d+", google_ads_version):
            raise MktError("Give --google-ads-version, e.g. v22 (check the current version in the official documentation)")
        headers = _google_headers()
        if not headers:
            raise MktError("Google OAuth credentials are not set")
        dev = env_token("GOOGLE_ADS_DEVELOPER_TOKEN")
        if dev:
            headers["developer-token"] = dev
        resp = (
            http("GET", f"https://googleads.googleapis.com/{google_ads_version}/customers:listAccessibleCustomers", headers=headers) or {}
        )
        return f"Google Ads: {len(resp.get('resourceNames', []))} accessible accounts"
    if service == "youtube":
        key = env_token("YOUTUBE_API_KEY")
        # The Google Developers channel, used in the official quickstart. Costs 1 unit of the free quota.
        resp = (
            http(
                "GET",
                "https://www.googleapis.com/youtube/v3/channels",
                headers={"x-goog-api-key": key} if key else {},
                params={"part": "id", "id": "UC_x5XG1OV2P6uZZ5FSM9Ttw"},
            )
            or {}
        )
        return f"YouTube: request accepted ({len(resp.get('items', []))} channel returned)"
    if service == "meta":
        token = env_token("META_ACCESS_TOKEN") or env_token("IG_ACCESS_TOKEN")
        resp = (
            http(
                "GET",
                "https://graph.facebook.com/me",
                headers={"Authorization": f"Bearer {token}"} if token else {},
                params={"fields": "id"},
            )
            or {}
        )
        return "Meta: token accepted" if resp.get("id") else "Meta: no error, but no account ID returned"
    if service == "instagram-login":
        token = env_token("IG_ACCESS_TOKEN")
        if not token:
            raise MktError("IG_ACCESS_TOKEN is not set")
        resp = http("GET", "https://graph.instagram.com/me", params={"fields": "user_id", "access_token": token}) or {}
        return (
            "Instagram Login: token accepted"
            if resp.get("user_id") or resp.get("id")
            else "Instagram Login: no error, but no account ID returned"
        )
    if service == "openai":
        resp = http("GET", "https://api.openai.com/v1/models", headers=bearer("OPENAI_API_KEY")) or {}
        return f"OpenAI: key accepted ({len(resp.get('data', []))} models listed; listing is free)"
    if service == "wordpress":
        if not wp_site or not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[^?#]*)?", wp_site):
            raise MktError("Give --wp-site https://your-site")
        import base64

        user, pw = env_token("WP_USER"), env_token("WP_APP_PASSWORD")
        headers = {"Authorization": "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()} if user and pw else {}
        resp = http("GET", wp_site.rstrip("/") + "/wp-json/wp/v2/users/me", headers=headers, params={"context": "edit"}) or {}
        return "WordPress: signed in" if resp.get("id") else "WordPress: no error, but no user returned"
    if service in CREDENTIALS:
        raise MktError(f"{service}: {CREDENTIALS[service]['note']}")
    raise MktError(f"Unknown service: {service}. Choose from {', '.join(CREDENTIALS)}")


# ---------------------------------------------------------------------------
# Command line (shared by every skill: python3 scripts/mkt_common.py <command>)
# ---------------------------------------------------------------------------


def _cli_init_data_repo(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py init-data-repo", description="Mark a private repository clone as the data repository")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--timezone", default="", help="IANA time zone for dates, e.g. Asia/Tokyo (default: UTC)")
    ap.add_argument("--currency", default="USD", help="Currency for spending caps, e.g. USD or JPY")
    args = ap.parse_args(argv)
    print(f"Created {init_data_repo(args.data_repo, args.timezone or None, args.currency)}")


def _cli_check(argv: Sequence[str]) -> None:
    """Exit 0 = nothing missing, 1 = something missing, 2 = error."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="mkt_common.py check", description="List missing basic information and config keys")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--require", nargs="*", default=[], help="config.json keys this skill needs, e.g. gsc_property social_accounts.x")
    args = ap.parse_args(argv)
    result = check_context(args.data_repo, args.product, args.require)
    if result["sections"]:
        print("Basic information not filled in: " + ", ".join(result["sections"]))
    if result["config"]:
        print("config.json keys not set: " + ", ".join(result["config"]))
    if result["sections"] or result["config"]:
        sys.exit(1)
    print("Nothing missing")


def _cli_budget(argv: Sequence[str]) -> None:
    """grant runs only after the user approved the amount in chat."""
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py budget", description="Show, grant or close the spending cap (0 by default)")
    ap.add_argument("action", choices=["show", "grant", "close"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--request", help="What the user asked for")
    ap.add_argument("--limit", type=float, help="Approved amount in the budget currency")
    ap.add_argument("--fx-rate", type=float, help="Budget currency per 1 USD (1 for USD)")
    ap.add_argument("--fx-source", help="Where the exchange rate came from")
    ap.add_argument("--expires-at", help="Only for an approved paid scheduled run: last valid date")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    if args.action == "show":
        print(budget_summary(load_budget(pdir)))
    elif args.action == "grant":
        if any(getattr(args, n) in (None, "") for n in ("request", "limit", "fx_rate", "fx_source")):
            raise MktError("grant needs --request --limit --fx-rate --fx-source")
        grant_budget(pdir, args.request, args.limit, args.fx_rate, args.fx_source, args.expires_at)
        print(budget_summary(load_budget(pdir)))
    else:
        closed = close_budget(pdir)
        if closed is None:
            print(budget_summary(load_budget(pdir)))
        else:
            cur = load_budget(pdir).get("currency", "")
            print(f"Closed: {closed['request']} / spent {closed['spent']:.2f} {cur} / the limit is back to 0")


def _cli_x_search(argv: Sequence[str]) -> None:
    """Paid route of mkt-01, mkt-05 and mkt-06."""
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py x-search", description="X API recent search (paid; needs a grant)")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--skill", required=True, help="Skill folder to save under")
    ap.add_argument("--name", required=True, help="Name of the saved file")
    ap.add_argument("--query", required=True)
    ap.add_argument("--max-posts", type=int, required=True)
    ap.add_argument("--unit-price-usd", type=float, required=True, help="Price per post from the official pricing page")
    ap.add_argument("--price-source", required=True, help="URL of the pricing page")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    posts = x_recent_search(pdir, args.query, args.max_posts, args.unit_price_usd, args.price_source)
    out = save_run(pdir, args.skill, args.name, {"source": "x_api", "query": args.query, "posts": posts})
    print(f"Saved {len(posts)} posts: {out}")


def _cli_credentials(argv: Sequence[str]) -> None:
    """Show which credential variables are set, and optionally probe services. Never prints values."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(
        prog="mkt_common.py credentials", description="Show which credentials are set (names only) and test connections"
    )
    ap.add_argument(
        "--probe",
        nargs="*",
        default=None,
        help=f"Services to test with one free read-only request (default: {' '.join(PROBE_DEFAULT)}); also google-ads, instagram-login, wordpress",
    )
    ap.add_argument("--wp-site", help="WordPress site URL for the wordpress probe")
    ap.add_argument("--google-ads-version", help="Google Ads API version for the google-ads probe, e.g. v22")
    ap.add_argument("--ga4-property", help="GA4 property ID to include in the google probe")
    args = ap.parse_args(argv)
    if args.probe is None:
        for c in credentials_overview():
            env = ", ".join([f"{v}=set" for v in c["set"]] + [f"{v}=unset" for v in c["unset"]])
            secret = f" | network secret: {c['secret']}" if c["secret"] else " | no network secret"
            note = f" | {c['note']}" if c["note"] else ""
            print(f"{c['service']} ({c['label']}): {env}{secret}{note}")
        print("A network secret cannot be seen from the session; use --probe to test it.")
        return
    failed = False
    for service in args.probe or PROBE_DEFAULT:
        try:
            result = probe(
                service, wp_site=args.wp_site, google_ads_version=args.google_ads_version, ga4_property=args.ga4_property, http=http_json
            )
            print(f"OK   {result}")
        except MktError as e:
            failed = True
            print(f"FAIL {service}: {e}")
    if failed:
        sys.exit(1)


def _parse_fields(pairs: Sequence[str]) -> dict:
    """key=value pairs; a value that is valid JSON (number, list, object, true/false/null) is stored as JSON."""
    out: dict[str, Any] = {}
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not re.fullmatch(r"[a-z][a-z0-9_]*", key):
            raise MktError(f"--field must look like key=value with a lowercase key: {pair}")
        try:
            out[key] = json.loads(raw)
        except json.JSONDecodeError:
            out[key] = raw
    return out


def _cli_record(argv: Sequence[str]) -> None:
    """Append an analysis, proposal, decision or result to history/<skill>.jsonl."""
    import argparse

    ap = argparse.ArgumentParser(
        prog="mkt_common.py record",
        description="Append one entry to history/<skill>.jsonl (analysis, proposal, decision, result...)",
    )
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--skill", required=True, help="The skill folder name, e.g. mkt-01-competitor-watch")
    ap.add_argument("--type", required=True, help="Kind of entry, e.g. analysis, proposal, decision, result")
    ap.add_argument("--status", required=True, choices=HISTORY_STATUSES)
    ap.add_argument("--entry-file", help="JSON object with the entry's content (for long or nested content)")
    ap.add_argument("--field", action="append", default=[], help="key=value (repeatable); JSON values are kept as JSON")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    fields: dict[str, Any] = {}
    if args.entry_file:
        content = read_input(args.entry_file)
        if not isinstance(content, dict):
            raise MktError("--entry-file must contain a JSON object")
        fields.update(content)
    fields.update(_parse_fields(args.field))
    if not fields:
        raise MktError("Give the content with --entry-file or --field")
    entry = record_history(pdir, args.skill, args.type, args.status, fields)
    print(f"Recorded in history/{args.skill}.jsonl: {entry['type']} ({entry['status']})")


def _cli_save(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py save", description="Commit every change in the data repository and push it")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--message", required=True, help="What this run saved, e.g. 'mkt-01 weekly check for demo'")
    ap.add_argument("--no-push", action="store_true", help="Commit only")
    args = ap.parse_args(argv)
    print(save_data_repo(args.data_repo, args.message, push=not args.no_push))


def _cli_config(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py config", description="Show or set config.json keys (values are checked)")
    ap.add_argument("action", choices=["show", "set", "unset"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--key", help="Key to set or unset")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--value", help="A text value")
    group.add_argument("--json", dest="json_value", help="A JSON value (list, object, number)")
    group.add_argument("--json-file", help="A file holding the JSON value")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    if args.action == "show":
        print(json.dumps(load_config(pdir), ensure_ascii=False, indent=2))
        return
    if not args.key:
        raise MktError(f"{args.action} needs --key")
    if args.action == "unset":
        empty = DEFAULT_CONFIG.get(args.key)
        set_config(pdir, args.key, json.loads(json.dumps(empty)))
        print(f"{args.key} cleared")
        return
    if args.value is not None:
        value: Any = args.value
    elif args.json_value is not None:
        try:
            value = json.loads(args.json_value)
        except json.JSONDecodeError as e:
            raise MktError(f"--json is not valid JSON ({e})") from e
    elif args.json_file:
        value = read_input(args.json_file)
    else:
        raise MktError("set needs --value, --json or --json-file")
    set_config(pdir, args.key, value)
    print(f"{args.key} set")


def _main(argv: Sequence[str] | None = None) -> None:
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {
        "init-data-repo": _cli_init_data_repo,
        "check": _cli_check,
        "config": _cli_config,
        "record": _cli_record,
        "save": _cli_save,
        "budget": _cli_budget,
        "x-search": _cli_x_search,
        "credentials": _cli_credentials,
    }
    if not argv or argv[0] not in commands:
        print(f"Usage: python3 mkt_common.py {{{'|'.join(commands)}}} --help", file=sys.stderr)
        sys.exit(2)
    try:
        commands[argv[0]](argv[1:])
    except MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    _main()
