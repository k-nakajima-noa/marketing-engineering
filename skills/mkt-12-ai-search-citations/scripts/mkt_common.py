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


class RobotsDisallowed(MktError):
    """robots.txt does not allow the page (or answered with a server error, which RFC 9309 treats
    as disallowing the whole site). Such a page is read only from text the user copies themselves."""


class HttpStatusError(MktError):
    """The service answered with an HTTP error status (kept in .status)."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class OutcomeUnknown(MktError):
    """The request was sent but no answer came back (a timeout or a dropped connection), so the
    service may have done the work and charged for it. A paid call that ends this way stays charged."""


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to the same scheme and host, so headers such as Authorization
    (which urllib keeps on a redirect) never reach another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urllib.parse.urlsplit(req.full_url), urllib.parse.urlsplit(newurl)
        if (old.scheme, old.netloc.lower()) != (new.scheme, new.netloc.lower()):
            raise MktError(f"{old.netloc} redirected to another host ({new.scheme}://{new.netloc}); the request was not repeated there")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_API_OPENER = urllib.request.build_opener(_SameHostRedirect)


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


def read_csv_rows(path: Path | str, header_has: Sequence[str] = ()) -> list[dict[str, str]]:
    """Rows of a CSV or TSV export as dictionaries keyed by the header.

    - Encoding: UTF-8 (with or without BOM), UTF-16 with a BOM (the "Excel CSV" of Google's ad
      tools), then Shift_JIS (cp932), the encoding of many Japanese exports.
    - Delimiter: a tab if the header line has tabs and no commas outside quotes, otherwise a comma.
    - Report title lines above the header (for example a report name and a date range) are skipped:
      the header is the first line that has every column named in `header_has`.
    """
    import csv
    import io

    p = Path(path)
    if not p.is_file():
        raise MktError(f"CSV file not found: {p}")
    raw = p.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings: tuple[str, ...] = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp932")
    for enc in encodings:
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MktError(f"{p} is not UTF-8, UTF-16 or Shift_JIS; export it again as UTF-8 CSV")
    lines = text.splitlines()
    start = 0
    if header_has:
        wanted = [c.strip() for c in header_has if c]
        for i, line in enumerate(lines):
            delim = "\t" if "\t" in line else ","
            cells = [c.strip() for c in next(csv.reader([line], delimiter=delim), [])]
            if all(w in cells for w in wanted):
                start = i
                break
        else:
            raise MktError(f"No header line in {p} has the columns: {', '.join(wanted)}")
    body = "\n".join(lines[start:])
    delim = "\t" if "\t" in (lines[start] if lines else "") else ","
    rows = list(csv.DictReader(io.StringIO(body), delimiter=delim))
    if not rows:
        raise MktError(f"{p} has no data rows")
    return [{(k or "").strip(): (v or "").strip() if isinstance(v, str) else "" for k, v in r.items()} for r in rows]


def parse_number(text: Any, label: str, decimal: str | None = None) -> float:
    """A number as exports write it: "1,234", "¥1,234", "$12.50", "12.3%" (-> 12.3), "" (-> 0),
    full-width digits, and a decimal comma ("12,50" -> 12.5, "1.234,5" -> 1234.5).

    Rules for separators: with both "." and ",", the one that comes last is the decimal point.
    With commas only, "1,234" and "1,234,567" (groups of three) are thousands; a single comma
    followed by one or two digits is a decimal comma; anything else is refused as ambiguous.
    With `decimal` ("." or ",") the export's decimal mark is known and the other mark is a
    thousands separator. Values that are not finite (NaN, infinity) are refused.
    """
    if isinstance(text, bool):
        raise MktError(f"{label} is not a number: {text}")
    if isinstance(text, (int, float)):
        value = float(text)
    else:
        s = unicodedata.normalize("NFKC", str(text or ""))
        s = re.sub(r"[\s¥$€£%]", "", s)
        if s in ("", "-", "--"):
            return 0.0
        if decimal in (".", ","):
            s = s.replace("." if decimal == "," else ",", "").replace(",", ".")
        elif "," in s and "." in s:
            s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
        elif "," in s:
            if re.fullmatch(r"-?\d{1,3}(,\d{3})+", s):
                s = s.replace(",", "")
            elif re.fullmatch(r"-?\d+,\d{1,2}", s):
                s = s.replace(",", ".")
            else:
                raise MktError(f"{label} has commas that are neither thousands nor a decimal comma: {text}")
        if not re.fullmatch(r"-?(\d+\.?\d*|\.\d+)", s):
            raise MktError(f"{label} is not a number: {text}")
        value = float(s)
    if not math.isfinite(value):
        raise MktError(f"{label} is not a finite number: {text}")
    return value


def csv_column(row: dict[str, str], column: str, label: str) -> str:
    if column not in row:
        raise MktError(f"Column '{column}' ({label}) is not in the CSV. Columns: {', '.join(row)}")
    return row[column]


DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[T ].*)?")


def parse_date(value: Any, label: str) -> dt.date:
    """A date written as YYYY-MM-DD, optionally followed by a time ("2026-01-02T10:00:00Z")."""
    m = DATE_RE.fullmatch(str(value).strip()) if isinstance(value, (str, dt.date)) else None
    try:
        if not m:
            raise ValueError
        return dt.date.fromisoformat(m.group(1))
    except ValueError as e:
        raise MktError(f"{label} is not a valid date (YYYY-MM-DD): {value}") from e


def parse_export_date(value: str, label: str, fmt: str | None = None) -> dt.date:
    """A date from an export. With `fmt` (strptime format, e.g. "%b %d, %Y") that format is used.
    Without it: YYYY-MM-DD or YYYY/M/D, optionally followed by a time."""
    text = unicodedata.normalize("NFKC", str(value or "")).strip()
    if fmt:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError as e:
            raise MktError(f"{label} does not match the date format {fmt}: {value}") from e
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T ].*)?", text)
    if not m:
        raise MktError(f"{label} is not a date like YYYY-MM-DD or YYYY/M/D: {value}. Give the export's format with --date-format")
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError as e:
        raise MktError(f"{label} is not a valid date: {value}") from e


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


# Ads (mkt-04): the last 14 full days against the 28 days before them (long enough to collect
# conversions, short enough to react). Yesterday is the last full day.
AD_RECENT_DAYS = 14
AD_BASELINE_DAYS = 28


def ad_periods(baseline: str | None, recent: str | None, *, today: str | None = None) -> tuple[str, str]:
    """The baseline and recent periods for ad fatigue: the given ones, or the default rule."""
    if bool(baseline) != bool(recent):
        raise MktError("Give both --baseline and --recent, or neither for the default periods")
    if recent and baseline:
        _, b1 = parse_range(baseline)
        r0, _ = parse_range(recent)
        if b1 >= r0:
            raise MktError("The baseline must end before the recent period starts")
        return baseline, recent
    recent = trailing_range(AD_RECENT_DAYS, 1, today=today)
    return preceding_range(recent, AD_BASELINE_DAYS), recent


# GA4 data is complete within about a day. (Search Console's delay is read from the data itself:
# gsc_last_data_date.)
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
    _check_skill_and_name(skill, name)
    date = parse_date(date or today_str(), "date").isoformat()
    payload = {
        "schema_version": SCHEMA_VERSION,
        "skill": skill,
        "name": name,
        "saved_at": now().isoformat(timespec="seconds"),
        "data": data,
    }
    return write_json(pdir / "data" / skill / date / f"{name}.json", payload)


SKILL_RE = re.compile(r"^mkt-\d{2}-[a-z0-9-]+$")
RUN_NAME_RE = re.compile(r"^[a-z0-9_-]{1,64}$")


def _check_skill_and_name(skill: str, name: str | None) -> None:
    """Skill and run names become folder and file names, so only safe names are accepted."""
    if not SKILL_RE.match(skill or ""):
        raise MktError(f"Not a skill name: {skill}")
    if name is not None and not RUN_NAME_RE.match(name or ""):
        raise MktError(f"A run name may contain lowercase letters, digits, _ and - only: {name}")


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
    _check_skill_and_name(skill, None)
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
        if not RUN_NAME_RE.match(name):
            raise MktError(f"Not a saved run name: {name}")
        path, data = latest_run(pdir, skill, name)
        return str(path), data
    return value, unwrap_run(read_input(value))


HISTORY_STATUSES = ("pending_approval", "approved", "rejected", "applied", "sent", "recorded")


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


# What the skills write in the data repository. Nothing else is committed.
DATA_REPO_PATHS = ("products", DATA_REPO_MARKER)
SECRET_ENV_NAMES = (
    "GOOGLE_ACCESS_TOKEN", "GOOGLE_ADS_DEVELOPER_TOKEN", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN",
    "IG_ACCESS_TOKEN", "META_ACCESS_TOKEN", "OPENAI_API_KEY", "PERPLEXITY_API_KEY", "WP_APP_PASSWORD",
    "X_BEARER_TOKEN", "YOUTUBE_API_KEY",
)
SECRET_JSON_KEYS = {"access_token", "refresh_token", "client_secret", "api_key", "private_key", "password", "bearer_token"}
SECRET_FILE_RE = re.compile(r"(^|/)(\.env(\..*)?|.*\.(pem|key|p12|pfx)|id_(rsa|ed25519|ecdsa)|credentials(\.json)?|client_secret.*\.json)$", re.I)
PEM_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
ENV_ASSIGN_RE = re.compile(r"\b(" + "|".join(SECRET_ENV_NAMES) + r")\s*[=:]\s*['\"]?[^\s'\"]{16,}")


def find_secrets(root: Path, rel_paths: Sequence[str]) -> list[str]:
    """Files among rel_paths that look like credentials, with the reason. Checked: the file name
    (.env, keys, credential files), private-key blocks, one of the credential environment variables
    above assigned a value, and JSON files whose top-level keys are credential names."""
    found = []
    for rel in rel_paths:
        if SECRET_FILE_RE.search(rel):
            found.append(f"{rel} (file name)")
            continue
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if PEM_RE.search(text):
            found.append(f"{rel} (private key)")
        elif ENV_ASSIGN_RE.search(text):
            found.append(f"{rel} (a credential environment variable with a value)")
        elif rel.endswith(".json"):
            with contextlib.suppress(json.JSONDecodeError):
                data = json.loads(text)
                if isinstance(data, dict) and SECRET_JSON_KEYS & {str(k).lower() for k in data}:
                    found.append(f"{rel} (credential keys)")
    return found


def save_data_repo(data_repo: Path | str, message: str, push: bool = True) -> str:
    """Commit what the skills wrote (products/ and mkt-data.json) and push it. Returns what happened.

    Files that look like credentials stop the commit before anything is committed. Deleting
    such a file is allowed, so a file committed by mistake can be removed."""
    root = Path(data_repo)
    require_data_repo(root)
    if not message.strip():
        raise MktError("--message is required (what this run saved)")
    inside = _git(root, "rev-parse", "--show-toplevel")
    if inside.returncode != 0:
        raise MktError(f"{root} is not a git repository")
    if Path(inside.stdout.strip()).resolve() != root.resolve():
        raise MktError(f"--data-repo must be the top folder of the repository ({inside.stdout.strip()})")
    paths = [p for p in DATA_REPO_PATHS if (root / p).exists() or _git(root, "ls-files", "--", p).stdout.strip()]
    # budget.lock only exists while a run writes budget.json; one left by a killed run must not
    # reach other clones, where it would block spending until it is ten minutes old
    add = _git(root, "add", "-A", "--", *paths, ":(exclude,glob)products/*/budget.lock") if paths else None
    if add is not None and add.returncode != 0:
        raise MktError(f"git add failed: {add.stderr.strip()}")
    staged = _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").stdout.split("\0")
    secrets = find_secrets(root, [p for p in staged if p])
    if secrets:
        _git(root, "reset", "-q")
        raise MktError(
            "Nothing was committed: these files look like credentials. Move them out of the data repository "
            "and pass credentials through environment variables: " + "; ".join(secrets)
        )
    if _git(root, "diff", "--cached", "--quiet").returncode == 0:
        result = "Nothing to commit"
    else:
        commit = _git(root, "commit", "-q", "-m", message)
        if commit.returncode != 0:
            raise MktError(f"git commit failed: {commit.stderr.strip() or commit.stdout.strip()}")
        result = "Committed"
    if push:
        remotes = _git(root, "remote").stdout.split()
        if not remotes:
            raise MktError(f"{result}, but the repository has no remote to push to")
        has_upstream = _git(root, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}").returncode == 0
        if has_upstream:
            pushed = _git(root, "push", "-q")
        elif len(remotes) == 1:
            pushed = _git(root, "push", "-q", "-u", remotes[0], "HEAD")
        else:
            raise MktError(f"{result}, but the branch has no upstream and there are several remotes ({', '.join(remotes)}); set one with git push -u")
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
    "ad_accounts": {"meta": "", "google_ads": ""},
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
    if key == "ad_accounts":
        ok = isinstance(v, dict) and set(v) <= {"meta", "google_ads"} and all(
            isinstance(x, str) and (x == "" or x.isdigit()) for x in v.values()
        )
        return "" if ok else 'an object {"meta": "<ad account ID, digits without act_>", "google_ads": "<customer ID, digits without dashes>"}'
    return "a known key"


def _empty_value(v: Any) -> bool:
    """Unset: an empty text, list or object, None, or an object whose values are all unset."""
    if v in ("", [], {}, None):
        return True
    return isinstance(v, dict) and all(_empty_value(x) for x in v.values())


def set_config(pdir: Path, key: str, value: Any) -> dict:
    """Set one key of config.json after checking its shape. Unknown keys are refused (typos)."""
    if key not in DEFAULT_CONFIG or key == "schema_version":
        raise MktError(f"Unknown config key: {key}. Known keys: {', '.join(k for k in DEFAULT_CONFIG if k != 'schema_version')}")
    problem = _check_config_value(key, value)
    if problem:
        raise MktError(f"{key} must be {problem}")
    cfg = load_config(pdir)
    had = key in cfg and not _empty_value(cfg[key])
    cfg[key] = value
    write_json(pdir / "config.json", cfg)
    cleared = _empty_value(value)
    append_history(pdir, "mkt-00-context", {"type": "config_update", "key": key, "change": "cleared" if cleared else ("changed" if had else "set"), "status": "recorded"})
    return cfg


def set_context_section(pdir: Path, title: str, text: str) -> list[str]:
    """Replace the body of one "## <title>" section of context.md (its hint comment is kept) and
    record the change. Returns the sections still unfilled."""
    path = pdir / "context.md"
    body = (text or "").strip()
    if not body:
        raise MktError('The section text is empty. Write "Unknown (checked YYYY-MM-DD)" if it is not known')
    if re.search(r"^## ", body, flags=re.M):
        raise MktError("The section text must not contain '## ' headings")
    current = path.read_text(encoding="utf-8")
    pattern = re.compile(r"(^## " + re.escape(title.strip()) + r"[ \t]*\n)((?:<!--.*?-->\n)?)(.*?)(?=^## |\Z)", flags=re.S | re.M)
    m = pattern.search(current)
    if not m:
        titles = re.findall(r"^## (.+?)\s*$", current, flags=re.M)
        raise MktError(f"context.md has no section '{title}'. Sections: {', '.join(titles)}")
    updated = current[: m.start(3)] + body + "\n\n" + current[m.end(3):]
    path.write_text(updated.rstrip("\n") + "\n", encoding="utf-8")
    append_history(pdir, "mkt-00-context", {"type": "context_update", "section": title.strip(), "status": "recorded"})
    return unfilled_sections(updated)


def save_draft_file(pdir: Path, skill: str, src: Path | str, name: str | None = None, date: str | None = None) -> Path:
    """Copy a draft (script, article, brief...) to drafts/<mkt-NN>/<date>/<name> and return its path
    relative to the product folder. An existing file of the same name is never overwritten."""
    _check_skill_and_name(skill, None)
    src = Path(src)
    if not src.is_file():
        raise MktError(f"Draft file not found: {src}")
    name = name or src.name
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name) or ".." in name:
        raise MktError(f"A draft name may contain letters, digits, '.', '_' and '-' only: {name}")
    date = parse_date(date or today_str(), "date").isoformat()
    dest = pdir / "drafts" / "-".join(skill.split("-")[:2]) / date / name
    if dest.exists():
        raise MktError(f"{dest.relative_to(pdir)} already exists; give another --name")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(src.read_bytes())
    return dest.relative_to(pdir)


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
    grant = data.get("active_grant")
    if grant is not None:
        ok = isinstance(grant, dict) and all(
            _finite(grant.get(k)) for k in ("limit", "spent", "fx_rate")
        ) and grant["limit"] > 0 and grant["fx_rate"] > 0 and grant["spent"] >= 0
        if not ok:
            raise BudgetExceeded("The active grant in budget.json is broken (limit, spent or rate is not a valid number). Check the file")
    return data


def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _new_id() -> str:
    import secrets

    return now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3)


@contextlib.contextmanager
def _budget_lock(pdir: Path, wait_seconds: float = 30):
    """Hold budget.lock while budget.json is read and written, so two runs at the same time cannot
    both spend the same remaining amount. A lock older than 10 minutes is treated as left behind."""
    lock = pdir / "budget.lock"
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - lock.stat().st_mtime > 600:
                    lock.unlink()
                    continue
            if time.monotonic() > deadline:
                raise BudgetExceeded("Another run is using budget.json; try again when it has finished") from None
            time.sleep(0.2)
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        with contextlib.suppress(OSError):
            lock.unlink()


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
    if not _finite(limit) or limit <= 0:
        raise MktError("The approved amount must be a number greater than 0")
    if not _finite(fx_rate) or fx_rate <= 0:
        raise MktError("The exchange rate must be a number greater than 0")
    if not request.strip() or not fx_source.strip():
        raise MktError("The request and the exchange-rate source are required")
    if expires_at is not None:
        expires_at = parse_date(expires_at, "expires_at").isoformat()
        if expires_at < today_str():
            raise MktError("expires_at is in the past")
    with _budget_lock(pdir):
        budget = load_budget(pdir)
        today = today_str()
        current = budget.get("active_grant")
        if current and not _grant_expired(current, today):
            raise MktError("A grant is already active. Close it first with: budget close")
        if current:  # an expired grant is closed in the ledger before the new one starts
            budget["ledger"].append({"type": "close", "at": now().isoformat(timespec="seconds"), "id": current["id"], "spent": round(current["spent"], 4), "reason": "expired"})
        grant = {
            "id": _new_id(),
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
    with _budget_lock(pdir):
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


class Reservation(float):
    """The cost reserved by charge(), in the budget currency, with the ids needed to return part of it."""

    charge_id: str
    grant_id: str

    def __new__(cls, value: float, charge_id: str, grant_id: str) -> Reservation:
        obj = super().__new__(cls, value)
        obj.charge_id, obj.grant_id = charge_id, grant_id
        return obj


def charge(
    pdir: Path,
    service: str,
    units: float,
    unit_price_usd: float | None,
    price_source: str | None,
    note: str = "",
) -> Reservation:
    """Reserve the cost of a paid call before making it. Returns the cost in the budget currency.

    Raises if there is no grant, the grant expired, the remaining amount is too
    small, or the unit price is unknown.
    """
    if unit_price_usd is None or not _finite(unit_price_usd) or unit_price_usd < 0 or not price_source:
        raise UnknownPrice(f"The unit price and its source for {service} are not given, so it will not be called")
    if not _finite(units) or units < 0:
        raise MktError("The number of units must be a number of 0 or more")
    with _budget_lock(pdir):
        budget = load_budget(pdir)
        grant = budget.get("active_grant")
        cur = budget.get("currency", "")
        if grant is None:
            raise BudgetExceeded(f"{service} is paid and there is no approved amount, so it will not be called (limit 0)")
        if _grant_expired(grant, today_str()):
            raise BudgetExceeded(f"The grant expired on {grant['expires_at']}, so it will not be called")
        cost = units * unit_price_usd * grant["fx_rate"]
        remaining = grant["limit"] - grant["spent"]
        if not math.isfinite(cost) or cost > remaining + 1e-9:
            raise BudgetExceeded(
                f"The expected cost of {service} ({cost:.2f} {cur}) exceeds the remaining {remaining:.2f} {cur}, so it will not be called"
            )
        grant["spent"] += cost
        charge_id = _new_id()
        budget["ledger"].append(
            {
                "type": "charge",
                "at": now().isoformat(timespec="seconds"),
                "id": charge_id,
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
    return Reservation(cost, charge_id, grant["id"])


def refund(pdir: Path, service: str, reservation: Reservation, note: str, amount: float | None = None) -> float:
    """Return all or part of a reservation that was certainly not used: the call was refused before
    the service did any work, or fewer results came back than were reserved. Returns the amount
    returned. Nothing is returned if the reservation's grant is no longer the active one."""
    if not isinstance(reservation, Reservation):
        raise MktError("refund needs the reservation that charge() returned")
    back = float(reservation) if amount is None else amount
    if not _finite(back) or back <= 0:
        return 0.0
    back = min(back, float(reservation))
    with _budget_lock(pdir):
        budget = load_budget(pdir)
        grant = budget.get("active_grant")
        if grant is None or grant["id"] != reservation.grant_id:
            return 0.0
        grant["spent"] = max(0.0, grant["spent"] - back)
        budget["ledger"].append(
            {
                "type": "refund",
                "at": now().isoformat(timespec="seconds"),
                "charge_id": reservation.charge_id,
                "grant_id": grant["id"],
                "service": service,
                "cost": round(back, 6),
                "note": note,
            }
        )
        write_json(pdir / "budget.json", budget)
    return back


def settle(pdir: Path, service: str, reservation: Reservation, actual: float, note: str) -> float:
    """After a paid call whose real cost is known from the service's usage report: return the
    unused part of the reservation, or record the excess when the call cost more than was
    reserved (the excess is recorded even past the limit, so the ledger matches the bill, and
    the caller must stop making paid calls). Returns the excess (0 when within the reservation)."""
    if not _finite(actual) or actual < 0:
        raise MktError("The actual cost must be a number of 0 or more")
    if actual <= float(reservation):
        refund(pdir, service, reservation, note=f"{note}; actual {actual:.6f}", amount=float(reservation) - actual)
        return 0.0
    excess = actual - float(reservation)
    with _budget_lock(pdir):
        budget = load_budget(pdir)
        grant = budget.get("active_grant")
        if grant is not None and grant["id"] == reservation.grant_id:
            grant["spent"] += excess
        budget["ledger"].append(
            {
                "type": "overrun",
                "at": now().isoformat(timespec="seconds"),
                "charge_id": reservation.charge_id,
                "grant_id": reservation.grant_id,
                "service": service,
                "cost": round(excess, 6),
                "note": note,
            }
        )
        write_json(pdir / "budget.json", budget)
    return excess


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------


def holm(pvalues: Sequence[float | None]) -> list[float | None]:
    """Holm step-down adjusted p-values (None stays None). Used whenever one run makes several
    tests, so that the chance of any false "significant" stays at alpha (Holm 1979)."""
    idx = sorted((p, i) for i, p in enumerate(pvalues) if p is not None)
    m = len(idx)
    adjusted: list[float | None] = [None] * len(pvalues)
    running = 0.0
    for rank, (p, i) in enumerate(idx):
        running = max(running, min(1.0, (m - rank) * p))
        adjusted[i] = running
    return adjusted


def views_needed(base_rate: float, min_lift: float, alpha: float, power: float = 0.8, tests: int = 1) -> int:
    """People needed in each group to detect a relative change of at least `min_lift` in a rate
    of `base_rate` with a two-sided two-proportion z-test (normal approximation; Fleiss, Statistical
    Methods for Rates and Proportions). alpha is divided by the number of tests (Bonferroni), a
    plan that stays valid under the Holm adjustment used when the results are compared."""
    from statistics import NormalDist

    if not (0 < base_rate < 1) or min_lift <= 0 or not (0 < alpha < 1) or not (0 < power < 1) or tests < 1:
        raise MktError("views_needed needs 0 < base_rate < 1, min_lift > 0, 0 < alpha < 1, 0 < power < 1 and tests >= 1")
    p1, p2 = base_rate, base_rate * (1 + min_lift)
    if p2 >= 1:
        raise MktError(f"A lift of {min_lift:.0%} on a rate of {base_rate:.1%} goes past 100%")
    z_a = NormalDist().inv_cdf(1 - alpha / tests / 2)
    z_b = NormalDist().inv_cdf(power)
    pbar = (p1 + p2) / 2
    n = (z_a * math.sqrt(2 * pbar * (1 - pbar)) + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p2 - p1) ** 2
    return math.ceil(n)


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


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE_RE = re.compile(r"\+?\d[\d\- ()]{8,}\d")


def mask_contacts(text: str) -> str:
    """Replace email addresses and phone numbers with [email] and [phone]."""
    return PHONE_RE.sub("[phone]", EMAIL_RE.sub("[email]", text or ""))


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
            with _API_OPENER.open(req, timeout=timeout) as resp:
                raw = resp.read()
            break
        except urllib.error.HTTPError as e:
            if attempt < HTTP_RETRIES and (e.code == 429 or (safe and e.code in _RETRY_STATUSES)):
                _sleep(_retry_wait(attempt, e.headers.get("Retry-After") if e.headers else None))
                attempt += 1
                continue
            detail = " ".join(e.read()[:500].decode("utf-8", "replace").split())
            hint = ""
            if e.code in (401, 403) and not any(k.lower() == "authorization" for k in hdrs):
                # nothing came from the environment variables; a network secret, if set, is added
                # on the way and cannot be seen here
                hint = (" No credential was sent from the environment variables: set them, or the"
                        " network secret, as the README's Credentials section says.")
            raise HttpStatusError(f"{host} returned an error (HTTP {e.code}): {detail}{hint}", e.code) from e
        except urllib.error.URLError as e:
            reason = str(e.reason)
            if "403" in reason or "407" in reason or "Tunnel" in reason:
                raise MktError(f"Connections to {host} are not allowed in this environment. Allow the domain (see README)") from e
            if safe and attempt < HTTP_RETRIES:
                _sleep(_retry_wait(attempt, None))
                attempt += 1
                continue
            raise MktError(f"Could not connect to {host}: {reason}") from e
        except OSError as e:  # timeouts and connection resets after the request was sent
            if safe and attempt < HTTP_RETRIES:
                _sleep(_retry_wait(attempt, None))
                attempt += 1
                continue
            raise OutcomeUnknown(f"The connection to {host} failed after the request was sent: {e}") from e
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
    else:
        raise MktError(f"Search Console has more than {max_rows} rows for {start_date}..{end_date}; use a shorter period or a filter")
    return rows


def gsc_last_data_date(site: str, *, today: str | None = None, http=http_json) -> dt.date:
    """The latest day Search Console has final data for. The API returns final data only by
    default, and a day's data becomes final a few days later (Google Search Central blog,
    "Fresher data in your site's Search Performance report"), so the delay is read, not assumed."""
    end = _today(today)
    start = end - dt.timedelta(days=30)
    rows = gsc_query(site, start.isoformat(), end.isoformat(), ["date"], http=http)
    dates = sorted(r["date"] for r in rows if r.get("date"))
    if not dates:
        raise MktError("Search Console has no data for the last 30 days for this property")
    return parse_date(dates[-1], "Search Console date")


def range_ending(end: dt.date, days: int) -> str:
    """The `days` days that end on `end`, as "YYYY-MM-DD:YYYY-MM-DD"."""
    if days < 1:
        raise MktError("A period needs at least one day")
    return f"{(end - dt.timedelta(days=days - 1)).isoformat()}:{end.isoformat()}"


GA4_FUNNEL_BREAKDOWN_LIMIT = 1000
# GA4 keeps the event data behind funnel reports for 2 months by default, or 14 months if the
# property's data retention is set so (GA4 Help: "Data retention"). Older periods come back empty.
GA4_RETENTION_NOTE = (
    "GA4 keeps the data behind funnel reports for 2 months unless the property's data retention is set to 14 months "
    "(Admin > Data collection and modification > Data retention), so this period may be outside it"
)


def ga4_funnel(
    property_id: str,
    start_date: str,
    end_date: str,
    stage_events: dict[str, str],
    *,
    breakdown: str | None = None,
    landing_page: str | None = None,
    http=http_json,
) -> dict:
    """People who went through the stages in order, from GA4's funnel report (free; Data API
    runFunnelReport, closed funnel: people must start at the first stage and are counted at a
    stage only if they completed the stages before it in order, as in GA4's funnel exploration).

    stage_events: {"visit": "session_start", "signup": "sign_up", ...} in funnel order.
    breakdown: a dimension to split by (e.g. landingPage, sessionDefaultChannelGroup).
    landing_page: count only people whose first stage happened in a session that landed on this path.
    Returns {"total": {stage: users}, "by": {value: {stage: users}}, "truncated": bool}; "truncated"
    means GA4 returned the first GA4_FUNNEL_BREAKDOWN_LIMIT breakdown values only.
    """
    if not re.fullmatch(r"\d+", str(property_id)):
        raise MktError("A GA4 property ID is numeric")
    if not stage_events:
        raise MktError("The mapping from stages to GA4 events (funnel_ga4_events) is not set")
    start_date, end_date = parse_range(f"{start_date}:{end_date}")
    stages = list(stage_events)
    steps = []
    for i, stage in enumerate(stages):
        expr: dict[str, Any] = {"funnelEventFilter": {"eventName": stage_events[stage]}}
        if i == 0 and landing_page:
            expr = {"andGroup": {"expressions": [expr, {"funnelFieldFilter": {
                "fieldName": "landingPage", "stringFilter": {"matchType": "EXACT", "value": landing_page}}}]}}
        steps.append({"name": stage, "filterExpression": expr})
    body: dict[str, Any] = {"dateRanges": [{"startDate": start_date, "endDate": end_date}], "funnel": {"isOpenFunnel": False, "steps": steps}}
    if breakdown:
        body["funnelBreakdown"] = {"breakdownDimension": {"name": breakdown}, "limit": GA4_FUNNEL_BREAKDOWN_LIMIT}
    url = f"https://analyticsdata.googleapis.com/v1alpha/properties/{property_id}:runFunnelReport"
    resp = http("POST", url, headers=_google_headers(), body=body, idempotent=True)
    table = (resp or {}).get("funnelTable") if isinstance(resp, dict) else None
    if not isinstance(table, dict):
        raise MktError("GA4 answered the funnel report in an unexpected shape (no funnelTable)")
    dims = [h.get("name") for h in table.get("dimensionHeaders", [])]
    mets = [h.get("name") for h in table.get("metricHeaders", [])]
    if "funnelStepName" not in dims or "activeUsers" not in mets:
        raise MktError("GA4's funnel report has no funnelStepName or activeUsers column")
    total = {stage: 0 for stage in stages}
    by: dict[str, dict[str, int]] = {}
    for r in table.get("rows", []):
        dv = [v.get("value", "") for v in r.get("dimensionValues", [])]
        mv = [v.get("value") for v in r.get("metricValues", [])]
        m = re.match(r"(\d+)\. ", dv[dims.index("funnelStepName")])
        if not m or not 1 <= int(m.group(1)) <= len(stages):
            raise MktError(f"GA4 returned an unknown funnel step: {dv[dims.index('funnelStepName')]}")
        stage = stages[int(m.group(1)) - 1]
        users = int(parse_number(mv[mets.index("activeUsers")], "activeUsers"))
        key = dv[dims.index(breakdown)] if breakdown and breakdown in dims else "RESERVED_TOTAL"
        if key == "RESERVED_TOTAL":
            total[stage] = users
        else:
            by.setdefault(key, {s: 0 for s in stages})[stage] = users
    return {"total": total, "by": by, "truncated": bool(breakdown) and len(by) >= GA4_FUNNEL_BREAKDOWN_LIMIT}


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
) -> tuple[list[dict], str | None]:
    """X API recent search (paid per post returned). Returns (posts, why it stopped early or None).
    A failure after some pages were paid for does not lose them: the posts so far are returned.

    The API returns 10-100 posts per request, so page sizes are decided first and
    their total (the most that can be billed) is reserved before the first call.
    Returned afterwards: the pages never requested, the part of each answered page that
    came back empty, and pages the API refused with a 4xx error (except 408). A page whose answer
    was lost (a timeout after sending) or that ended in a server error stays charged in full,
    because X may have billed it.
    """
    if not (1 <= max_posts <= 10000):
        raise MktError("The number of posts must be between 1 and 10000")
    sizes = page_sizes(max_posts, 10, 100)
    billable = sum(sizes)
    reserved = charge(pdir, "X API recent search", billable, unit_price_usd, price_source, note=query)
    fetched: list[dict] = []
    kept = 0  # posts that stay charged
    next_token = None
    stopped: str | None = None
    try:
        for size in sizes:
            params = {"query": query, "max_results": size, "tweet.fields": "created_at,public_metrics,lang,author_id"}
            if next_token:
                params["next_token"] = next_token
            try:
                resp = http("GET", "https://api.x.com/2/tweets/search/recent", headers=bearer("X_BEARER_TOKEN"), params=params)
            except OutcomeUnknown as e:
                kept += size
                stopped = str(e)
                break
            except HttpStatusError as e:
                if not (400 <= e.status < 500 and e.status != 408):
                    kept += size  # a server error may still have been billed
                stopped = str(e)
                break
            except MktError as e:  # not sent (for example the host is not allowed here)
                stopped = str(e)
                break
            data = (resp or {}).get("data", []) if isinstance(resp, dict) else None
            if not isinstance(data, list) or not all(isinstance(d, dict) and d.get("id") and isinstance(d.get("text"), str) for d in data):
                kept += size
                stopped = "The X API answered in an unexpected shape"
                break
            kept += len(data)
            fetched.extend(data)
            next_token = ((resp.get("meta") or {}) if isinstance(resp.get("meta"), dict) else {}).get("next_token")
            if not next_token:
                break
    finally:
        unused = billable - min(kept, billable)
        refund(pdir, "X API recent search", reserved, note=f"reserved {billable}, charged {min(kept, billable)}", amount=reserved * unused / billable)
    if stopped and not fetched:
        raise MktError(stopped)
    return fetched[:max_posts], stopped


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
PAGE_TOTAL_SECONDS = 60  # the most time one page (with its redirects) may take to arrive
_last_request_at: dict[str, float] = {}
_robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def _wait_for_host(host: str) -> None:
    last = _last_request_at.get(host)
    if last is not None:
        wait = PAGE_DELAY_SECONDS - (time.monotonic() - last)
        if wait > 0:
            _sleep(wait)
    _last_request_at[host] = time.monotonic()


def check_public_host(url: str) -> None:
    """Refuse addresses that are not on the public internet (this machine, the local network,
    cloud metadata addresses), so a page list or a redirect cannot reach internal services.
    A host name that does not resolve here is left to the proxy that resolves it."""
    import ipaddress
    import socket

    host = (urllib.parse.urlsplit(url).hostname or "").rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        raise MktError(f"Not a public address: {url}")
    try:
        addrs = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            addrs = {ipaddress.ip_address(a[4][0].split("%")[0]) for a in socket.getaddrinfo(host, None)}
        except (socket.gaierror, UnicodeError, ValueError):
            return
    if any(not a.is_global for a in addrs):
        raise MktError(f"Not a public address: {url}")


class _PageRedirect(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to a public http(s) address and, for pages (not robots.txt itself),
    only where that host's robots.txt allows it."""

    def __init__(self, check_robots: bool) -> None:
        super().__init__()
        self.check_robots = check_robots

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_url(newurl):
            raise MktError(f"redirected to a non-web address ({newurl})")
        check_public_host(newurl)
        if self.check_robots and not robots_allowed(newurl):
            raise RobotsDisallowed(f"redirected to {newurl}, which robots.txt does not allow fetching")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_PAGE_OPENER = urllib.request.build_opener(_PageRedirect(check_robots=True))
_ROBOTS_OPENER = urllib.request.build_opener(_PageRedirect(check_robots=False))


def _open(url: str, opener=None, *, robots: bool = False):
    req = urllib.request.Request(url, headers={"User-Agent": PAGE_USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5"})
    default = _ROBOTS_OPENER if robots else _PAGE_OPENER
    return (opener or default.open)(req, timeout=PAGE_TIMEOUT_SECONDS)


def _read_limited(resp, started: float) -> bytes:
    """Read at most PAGE_MAX_BYTES + 1 bytes, stopping once PAGE_TOTAL_SECONDS have passed."""
    chunks, size = [], 0
    while size <= PAGE_MAX_BYTES:
        if time.monotonic() - started > PAGE_TOTAL_SECONDS:
            raise MktError(f"took longer than {PAGE_TOTAL_SECONDS} seconds")
        chunk = resp.read(min(65536, PAGE_MAX_BYTES + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def robots_allowed(url: str, opener=None) -> bool:
    """Whether robots.txt lets this user agent read the URL. A missing robots.txt (404) allows everything."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots_cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            _wait_for_host(parts.netloc)
            check_public_host(base)
            with _open(base + "/robots.txt", opener, robots=True) as resp:
                rp.parse(_read_limited(resp, time.monotonic())[:PAGE_MAX_BYTES].decode("utf-8", "replace").splitlines())
            _robots_cache[base] = rp
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                rp.disallow_all = True  # the convention robotparser itself follows
                _robots_cache[base] = rp
            elif 400 <= e.code < 500:
                _robots_cache[base] = None  # no robots.txt: everything is allowed
            else:
                # RFC 9309 2.3.1.4: a server error on robots.txt means the whole site is treated as disallowed
                raise RobotsDisallowed(f"{base}/robots.txt answered HTTP {e.code}, so the site is treated as not allowing fetching (RFC 9309)") from e
        except (urllib.error.URLError, OSError) as e:
            reason = getattr(e, "reason", e)
            raise MktError(f"Could not reach {parts.netloc} from this environment ({reason})") from e
    rp_or_none = _robots_cache[base]
    return True if rp_or_none is None else rp_or_none.can_fetch(PAGE_USER_AGENT, url)


def fetch_page(url: str, opener=None) -> dict:
    """Fetch one public page. Returns {"url", "final_url", "status", "html"}; raises MktError with the reason."""
    if not is_url(url):
        raise MktError(f"Not an http(s) URL: {url}")
    check_public_host(url)
    if not robots_allowed(url, opener):
        raise RobotsDisallowed(f"robots.txt of {urllib.parse.urlsplit(url).netloc} does not allow fetching this page")
    _wait_for_host(urllib.parse.urlsplit(url).netloc)
    started = time.monotonic()
    try:
        with _open(url, opener) as resp:
            raw = _read_limited(resp, started)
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
    """Status of a URL as a visitor would see it: {"status", "final_url", "redirected"} or {"error"}.
    Only the status is read (the page body is not downloaded); robots.txt and public-address
    rules are the same as for fetch_page."""
    try:
        if not is_url(url):
            raise MktError(f"Not an http(s) URL: {url}")
        check_public_host(url)
        if not robots_allowed(url, opener):
            raise RobotsDisallowed(f"robots.txt of {urllib.parse.urlsplit(url).netloc} does not allow fetching this page")
        _wait_for_host(urllib.parse.urlsplit(url).netloc)
        with _open(url, opener) as resp:
            status = getattr(resp, "status", 200)
            final = resp.geturl() if hasattr(resp, "geturl") else url
    except urllib.error.HTTPError as e:
        return {"status": e.code}
    except (urllib.error.URLError, OSError) as e:
        return {"error": f"could not connect ({getattr(e, 'reason', e)})"}
    except MktError as e:
        return {"error": str(e)}
    return {"status": status, "final_url": final, "redirected": final.rstrip("/") != url.rstrip("/")}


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
    """Keys of config.json that are unset (empty string, list, dict, an object whose values are all
    unset, or missing). Dots address nested keys."""
    missing = []
    for key in keys:
        cur: Any = config
        for part in key.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if _empty_value(cur):  # outreach_sender starts as an object of empty texts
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


def check_own_wp_site(host: str, config: dict) -> None:
    """The WordPress password is only sent to the product's own site: the host of cms_site_url
    if it is set, otherwise the host of site_url or one of its subdomains."""
    own = urllib.parse.urlsplit(str(config.get("cms_site_url") or "")).hostname
    if own:
        if host != own:
            raise MktError(f"The WordPress site must be the one in cms_site_url ({own})")
        return
    base = urllib.parse.urlsplit(str(config.get("site_url") or "")).hostname
    if not base:
        raise MktError("Set site_url (or cms_site_url) in config.json before using WordPress")
    if host != base and not host.endswith("." + base):
        raise MktError(f"The WordPress site must be {base} or a subdomain of it; for another host set cms_site_url in config.json")


def probe(
    service: str,
    *,
    wp_site: str | None = None,
    wp_config: dict | None = None,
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
        if wp_config is None:
            raise MktError("The wordpress probe needs --data-repo and --product, so the password is sent only to the product's own site")
        check_own_wp_site(urllib.parse.urlsplit(wp_site).hostname or "", wp_config)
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
    _check_skill_and_name(args.skill, args.name)
    target = pdir / "data" / args.skill / today_str() / f"{args.name}.json"
    if target.exists():  # checked before paying, so paid posts are never overwritten
        raise MktError(f"{target} already exists (posts paid for earlier today). Use another --name")
    posts, stopped = x_recent_search(pdir, args.query, args.max_posts, args.unit_price_usd, args.price_source)
    out = save_run(pdir, args.skill, args.name, {"source": "x_api", "query": args.query, "posts": posts, "stopped_early": stopped})
    print(f"Saved {len(posts)} posts: {out}")
    if stopped:
        raise MktError(f"The search stopped early ({stopped}); the posts received were saved")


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
    ap.add_argument("--data-repo", help="Data repository (the wordpress probe checks the site against the product's config)")
    ap.add_argument("--product", help="Product slug (with --data-repo)")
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
    wp_config = load_config(require_product(args.data_repo, args.product)) if args.data_repo and args.product else None
    for service in args.probe or PROBE_DEFAULT:
        try:
            result = probe(
                service,
                wp_site=args.wp_site,
                wp_config=wp_config,
                google_ads_version=args.google_ads_version,
                ga4_property=args.ga4_property,
                http=http_json,
            )
            print(f"OK   {result}")
        except MktError as e:
            failed = True
            print(f"FAIL {service}: {e}")
    if failed:
        sys.exit(1)


# ---------------------------------------------------------------------------
# What each skill can do and what each of those needs (the one place this is written down:
# `setup` prints it with the product's current state, and tools/sync.py writes the README tables)
# ---------------------------------------------------------------------------
_GSC = ["searchconsole.googleapis.com", "oauth2.googleapis.com"]
_GA4 = ["analyticsdata.googleapis.com", "oauth2.googleapis.com"]
_X = {"services": ["x"], "hosts": ["api.x.com"], "paid": True}

# what / ja: one line for the user. config: config.json keys. services: keys of CREDENTIALS.
# permission: the least permission the credential needs. hosts: domains to allow. hosts_from:
# domains taken from the product's config ("competitors", "site" or "wordpress"). tools: programs
# that must be installed. paid: used only when the user asks and approves an amount.
SKILL_SETUP: dict[str, list[dict[str, Any]]] = {
    "mkt-00-context": [],
    "mkt-01-competitor-watch": [
        {"what": "Compare competitors' pages from text you copy in your browser", "ja": "ブラウザでコピーした本文から、競合のページの変化を調べる", "config": ["competitors"]},
        {"what": "Read competitors' pages automatically", "ja": "競合のページを自動で読む", "config": ["competitors"], "hosts_from": "competitors"},
        {"what": "Collect a competitor's X posts", "ja": "競合の X の投稿を集める", **_X},
    ],
    "mkt-02-growth-strategy": [
        {"what": "Find the stuck step from stage counts you export to a file", "ja": "ファイルに書き出した段階ごとの人数から、詰まっている段階を見つける", "config": ["funnel_stages"]},
        {"what": "Read the funnel from GA4", "ja": "GA4 からファネルを読む", "config": ["funnel_stages", "ga4_property_id", "funnel_ga4_events"],
         "services": ["google"], "permission": "analytics.readonly (read-only)", "hosts": _GA4},
    ],
    "mkt-03-competitor-ads": [
        {"what": "Analyse ads you copy from the Ad Library website", "ja": "広告ライブラリのサイトからコピーした広告を分析する", "config": ["competitors"]},
        {"what": "Fetch ads from the Meta Ad Library API", "ja": "Meta 広告ライブラリ API から広告を取る", "config": ["competitors"],
         "services": ["meta"], "permission": "a token of an account with identity confirmation (Ad Library API)", "hosts": ["graph.facebook.com"]},
    ],
    "mkt-04-ad-rotation": [
        {"what": "Find tired ads from CSV exports of any ads manager", "ja": "広告管理画面から書き出した CSV で、効果が落ちた広告を見つける"},
        {"what": "Fetch Meta ads numbers", "ja": "Meta 広告の数字を自動で取る", "config": ["ad_accounts.meta"],
         "services": ["meta"], "permission": "ads_read (read-only)", "hosts": ["graph.facebook.com"]},
        {"what": "Fetch Google Ads numbers", "ja": "Google 広告の数字を自動で取る", "config": ["ad_accounts.google_ads"],
         "services": ["google", "google-ads"], "permission": "adwords (Google Ads has no read-only scope)", "hosts": ["googleads.googleapis.com", "oauth2.googleapis.com"]},
        {"what": "Pause and resume the Meta ads you approve", "ja": "承認した Meta 広告を停止・再開する", "config": ["ad_accounts.meta"],
         "services": ["meta"], "permission": "ads_management (only for this; reading needs ads_read)", "hosts": ["graph.facebook.com"]},
    ],
    "mkt-05-social-content": [
        {"what": "Rank your posts from CSV analytics exports", "ja": "分析画面から書き出した CSV で、自分の投稿を順位付けする"},
        {"what": "Fetch YouTube videos and their numbers", "ja": "YouTube の動画と数字を取る", "services": ["youtube"], "permission": "an API key limited to YouTube Data API v3", "hosts": ["www.googleapis.com"]},
        {"what": "Fetch your Instagram posts' insights", "ja": "自分の Instagram の投稿のインサイトを取る", "config": ["social_accounts.instagram"],
         "services": ["meta"], "permission": "Instagram insights (read-only)", "hosts": ["graph.facebook.com"]},
        {"what": "Collect posts from X", "ja": "X の投稿を集める", **_X},
    ],
    "mkt-06-social-listening": [
        {"what": "Group what people say from mentions found by web search or copied by you", "ja": "Web 検索で見つけた声や、コピーした声をグループに分ける", "config": ["listening_queries"]},
        {"what": "Collect mentions from X", "ja": "X から声を集める", "config": ["listening_queries"], **_X},
    ],
    "mkt-07-seo-articles": [
        {"what": "Plan and write articles from ranking pages' headings you copy", "ja": "コピーした検索上位ページの見出しから、記事を計画して書く", "config": ["site_url", "language"]},
        {"what": "Read ranking pages and your sitemap automatically", "ja": "検索上位のページと自社のサイトマップを自動で読む", "config": ["site_url"], "hosts_from": "site"},
        {"what": "Use your Search Console queries", "ja": "Search Console の検索語を使う", "config": ["gsc_property"],
         "services": ["google"], "permission": "webmasters.readonly (read-only)", "hosts": _GSC},
        {"what": "Save articles to WordPress as drafts", "ja": "記事を WordPress に下書きとして保存する", "config": ["site_url"],
         "services": ["wordpress"], "permission": "an application password of a user who can edit posts", "hosts_from": "wordpress"},
    ],
    "mkt-08-programmatic-seo": [
        {"what": "Generate pages from your data and template", "ja": "データとひな形からページを作る"},
        {"what": "Measure the themes with Search Console", "ja": "Search Console でテーマごとの成果を測る", "config": ["site_url", "gsc_property"],
         "services": ["google"], "permission": "webmasters.readonly (read-only)", "hosts": _GSC, "hosts_from": "site"},
    ],
    "mkt-09-rank-recovery": [
        {"what": "Find pages that lost ranking from Search Console data you export to files", "ja": "ファイルに書き出した Search Console のデータから、順位が落ちたページを見つける"},
        {"what": "Detect drops and check recoveries from Search Console", "ja": "Search Console から順位の低下と回復を調べる", "config": ["gsc_property"],
         "services": ["google"], "permission": "webmasters.readonly (read-only)", "hosts": _GSC, "hosts_from": "site"},
        {"what": "Save rewrites to WordPress as proposals", "ja": "書き直しを WordPress 向けの提案として保存する", "config": ["site_url"],
         "services": ["wordpress"], "permission": "an application password of a user who can edit posts", "hosts_from": "wordpress"},
    ],
    "mkt-10-ugc-variants": [
        {"what": "Plan one-change variants and compare their results", "ja": "1か所だけ変えた動画の案を計画し、結果を比べる"},
        {"what": "Make the edited videos", "ja": "編集した動画を書き出す", "tools": ["ffmpeg", "ffprobe"]},
    ],
    "mkt-11-earned-media": [
        {"what": "Track outlets and prepare one request at a time", "ja": "掲載先を管理し、依頼を1件ずつ用意する", "config": ["competitors"]},
    ],
    "mkt-12-ai-search-citations": [
        {"what": "Measure mentions and citations from answers Claude writes from a web search", "ja": "Claude が Web 検索から書いた回答で、言及と引用を測る", "config": ["ai_search_questions", "brand_terms"]},
        {"what": "Ask OpenAI's model with web search", "ja": "OpenAI のモデルに Web 検索付きで質問する", "config": ["ai_search_questions", "brand_terms"],
         "services": ["openai"], "hosts": ["api.openai.com"], "paid": True},
        {"what": "Ask Perplexity", "ja": "Perplexity に質問する", "config": ["ai_search_questions", "brand_terms"],
         "services": ["perplexity"], "hosts": ["api.perplexity.ai"], "paid": True},
    ],
    "mkt-13-cvr-improvement": [
        {"what": "Judge an A/B test or before/after numbers from a file", "ja": "ファイルの数字から、A/B テストや変更前後を判定する"},
        {"what": "Find landing-page drop-off and compare before/after from GA4", "ja": "GA4 から、ランディングページの離脱と変更前後を調べる",
         "config": ["funnel_stages", "ga4_property_id", "funnel_ga4_events"], "services": ["google"], "permission": "analytics.readonly (read-only)", "hosts": _GA4},
        {"what": "See what visitors searched for (Search Console)", "ja": "訪問者が検索した言葉を見る（Search Console）", "config": ["gsc_property"],
         "services": ["google"], "permission": "webmasters.readonly (read-only)", "hosts": _GSC},
    ],
    "mkt-14-outreach": [
        {"what": "Track leads and draft one individual message each", "ja": "見込み客を管理し、1社ずつ個別の文面を下書きする", "config": ["outreach_sender", "outreach_daily_limit"]},
    ],
    "mkt-15-lifecycle": [
        {"what": "Check guidance rules, size who they reach, group support messages", "ja": "案内のルールを確かめ、届く人数を試算し、問い合わせをグループに分ける", "config": ["funnel_stages"]},
    ],
}


_SETUP_PROBES = ("google", "youtube", "meta", "wordpress")  # tested by `setup --probe` with what the config holds


def _config_hosts(config: dict, source: str) -> list[str]:
    urls: list[str] = []
    if source == "competitors":
        for c in config.get("competitors") or []:
            if isinstance(c, dict) and isinstance(c.get("urls"), dict):
                urls += [u for u in c["urls"].values() if isinstance(u, str)]
    elif source == "site":
        urls = [str(config.get("site_url") or "")]
    elif source == "wordpress":
        urls = [str(config.get("cms_site_url") or config.get("site_url") or "")]
    hosts = [urllib.parse.urlsplit(u).hostname for u in urls]
    return sorted({h for h in hosts if h})


def setup_status(pdir: Path, skill: str) -> dict:
    """What the skill can do for this product now, and what each other thing still needs.
    Credential values are never read out: only whether each environment variable is set."""
    import shutil

    if skill not in SKILL_SETUP:
        raise MktError(f"Unknown skill: {skill}. Known: {', '.join(SKILL_SETUP)}")
    config = load_config(pdir)
    items = []
    for cap in SKILL_SETUP[skill]:
        creds = []
        for name in cap.get("services", []):
            c = CREDENTIALS[name]
            unset = [v for v in c["env"] if not env_token(v)]
            if name == "meta":  # either variable serves
                unset = [] if len(unset) < len(c["env"]) else ["META_ACCESS_TOKEN"]
            creds.append({"service": name, "label": c["label"], "env": c["env"], "unset": unset, "secret": c["secret"], "note": c["note"]})
        hosts = list(cap.get("hosts", [])) + (_config_hosts(config, cap["hosts_from"]) if cap.get("hosts_from") else [])
        missing = missing_config(config, cap.get("config", []))
        tools_missing = [t for t in cap.get("tools", []) if not shutil.which(t)]
        unseen = [c for c in creds if c["unset"]]
        state = "needs" if missing or tools_missing or unseen else "ready"
        items.append({"what": cap["what"], "paid": bool(cap.get("paid")), "state": state, "missing_config": missing, "tools_missing": tools_missing,
                      "credentials": creds, "permission": cap.get("permission", ""), "hosts": hosts})
    used = bool(latest_runs(pdir, skill)) or (pdir / "history" / f"{skill}.jsonl").is_file()
    return {"skill": skill, "first_use": not used, "sections": unfilled_sections((pdir / "context.md").read_text(encoding="utf-8")), "items": items}


def _setup_lines(item: dict) -> list[str]:
    lines = []
    if item["missing_config"]:
        lines.append(f"    set in the settings (config set): {', '.join(item['missing_config'])}")
    if item["tools_missing"]:
        lines.append(f"    install: {', '.join(item['tools_missing'])}")
    for c in item["credentials"]:
        if not c["unset"]:
            continue
        where = (f"as a network secret ({c['secret']}), which keeps the value out of the session; or as environment variable {', '.join(c['unset'])}"
                 if c["secret"] else f"as environment variable {', '.join(c['unset'])} in an environment only the user uses ({c['note']})")
        lines.append(f"    credential for {c['label']}: {where}")
        if c["secret"] and c["service"] in _SETUP_PROBES:
            lines.append("      (a network secret cannot be seen from here: if one is set, --probe shows that it works)")
    if item["permission"] and any(c["unset"] for c in item["credentials"]):
        lines.append(f"    permission to give it: {item['permission']}")
    if item["hosts"] and (item["state"] == "needs" or item["credentials"]):
        lines.append(f"    domains to allow: {', '.join(item['hosts'])}")
    return lines


def setup_text(status: dict, product: str) -> str:
    free = [i for i in status["items"] if not i["paid"]]
    ready = [i for i in free if i["state"] == "ready"]
    needs = [i for i in free if i["state"] == "needs"]
    paid = [i for i in status["items"] if i["paid"]]
    when = ("First use of this skill for this product: tell the user the whole list below, in their language."
            if status["first_use"] else "Used before: tell the user only what their request needs and is still missing.")
    out = [f"{status['skill']} for {product}", when, "Go on with what works now; do not wait for the rest."]
    if status["sections"]:
        out.append("Basic information not filled in (mkt-00-context): " + ", ".join(status["sections"]))
    if ready:
        out.append("Works now:")
        for i in ready:
            out.append(f"- {i['what']}")
            if i["hosts"] and not i["credentials"]:
                out.append(f"    domains that must be allowed: {', '.join(i['hosts'])} (if a page cannot be reached, the user's copy works without it)")
    if needs:
        out.append("Works after a setting:")
        for i in needs:
            out.append(f"- {i['what']}")
            out += _setup_lines(i)
    if paid:
        out.append("Paid, only when the user asks and approves an amount:")
        for i in paid:
            out.append(f"- {i['what']}")
            out += _setup_lines(i)
    if any(c["unset"] for i in needs + paid for c in i["credentials"]):
        out.append("How to get each credential and where to enter it: README, Credentials (https://github.com/k-nakajima-noa/marketing-engineering#credentials). Never ask for a key in chat.")
    return "\n".join(out)


def _cli_setup(argv: Sequence[str]) -> None:
    """What a skill can do for the product now and what the rest needs; --probe tests the free connections."""
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py setup", description="What a skill can do now and what each other thing needs (settings, credentials, domains)")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--skill", required=True, nargs="+", help="One or more skill names, e.g. mkt-04-ad-rotation")
    ap.add_argument("--probe", action="store_true", help="Also make one free read-only request per service the skill uses (never a paid one)")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    config = load_config(pdir)
    for n, skill in enumerate(args.skill):
        status = setup_status(pdir, skill)
        print(("\n" if n else "") + setup_text(status, args.product))
        if not args.probe:
            continue
        services = list(dict.fromkeys(c["service"] for i in status["items"] if not i["paid"] for c in i["credentials"]))
        for service in services:
            if service not in _SETUP_PROBES:
                print(f"NOT TESTED {service}: test it with `credentials --probe {service}` (it needs more arguments)")
                continue
            try:
                site = str(config.get("cms_site_url") or config.get("site_url") or "") or None
                print("OK   " + probe(service, wp_site=site, wp_config=config, ga4_property=str(config.get("ga4_property_id") or "") or None, http=http_json))
            except MktError as e:
                print(f"FAIL {service}: {e}")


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


def _cli_context(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py context", description="Show context.md or replace one section of it")
    ap.add_argument("action", choices=["show", "set"])
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--section", help="The section heading, as written after '## ' in context.md")
    ap.add_argument("--text-file", help="A file with the section's new text (the user's words)")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    if args.action == "show":
        print((pdir / "context.md").read_text(encoding="utf-8"))
        return
    if not args.section or not args.text_file:
        raise MktError("set needs --section and --text-file")
    p = Path(args.text_file)
    if not p.is_file():
        raise MktError(f"Text file not found: {p}")
    left = set_context_section(pdir, args.section, p.read_text(encoding="utf-8"))
    print(f"Section '{args.section}' saved. Still unfilled: {', '.join(left) if left else 'none'}")


def latest_runs(pdir: Path, skill: str | None = None) -> list[dict]:
    """The latest saved run of every name (of one skill, or of all), with its date."""
    out = []
    base = pdir / "data"
    if not base.is_dir():
        return out
    for sdir in sorted(p for p in base.iterdir() if p.is_dir() and (skill is None or p.name == skill)):
        names = sorted({f.stem for f in sdir.glob("*/*.json")})
        for name in names:
            runs = list_runs(pdir, sdir.name, name)
            if runs:
                out.append({"skill": sdir.name, "name": name, "date": runs[-1].parent.name, "path": str(runs[-1].relative_to(pdir))})
    return out


def _cli_runs(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py runs", description="List the latest saved result of every kind, with its date")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--skill", help="Only this skill's results")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    if args.skill:
        _check_skill_and_name(args.skill, None)
    rows = latest_runs(pdir, args.skill)
    for r in rows:
        print(f"{r['date']}  {r['skill']}  {r['name']}  {r['path']}")
    if not rows:
        print("No saved results yet")


def _cli_draft(argv: Sequence[str]) -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="mkt_common.py draft", description="Save a draft under drafts/<mkt-NN>/<date>/ in the product folder")
    ap.add_argument("--data-repo", required=True)
    ap.add_argument("--product", required=True)
    ap.add_argument("--skill", required=True, help="The skill the draft belongs to, e.g. mkt-05-social-content")
    ap.add_argument("--file", required=True, help="The draft to save")
    ap.add_argument("--name", help="File name to save it as (default: the file's own name)")
    args = ap.parse_args(argv)
    pdir = require_product(args.data_repo, args.product)
    print(save_draft_file(pdir, args.skill, args.file, args.name))


def _main(argv: Sequence[str] | None = None) -> None:
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {
        "init-data-repo": _cli_init_data_repo,
        "check": _cli_check,
        "config": _cli_config,
        "record": _cli_record,
        "save": _cli_save,
        "context": _cli_context,
        "draft": _cli_draft,
        "runs": _cli_runs,
        "budget": _cli_budget,
        "x-search": _cli_x_search,
        "credentials": _cli_credentials,
        "setup": _cli_setup,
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
