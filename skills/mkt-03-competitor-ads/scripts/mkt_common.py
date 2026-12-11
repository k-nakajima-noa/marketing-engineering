"""Shared library for the mkt-* skills.

The single source of truth is lib/mkt_common.py in the marketing-engineering
repository. tools/sync.py copies it into every skill's scripts/ folder so each
skill stays self-contained. Do not edit the copies.

What it provides:
- The data repository (a separate, private repository) and per-product folders
- A spending cap that is 0 by default; paid calls need an explicit user grant
- A one-sided two-proportion test
- Text normalisation, similarity and clustering (works for Japanese too)
- HTTP helpers and Google Search Console / GA4 / X API calls

Only the Python standard library is used.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import difflib
import hashlib
import json
import math
import os
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from collections.abc import Sequence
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


def http_json(
    method: str,
    url: str,
    *,
    headers: dict | None = None,
    params: dict | None = None,
    body: Any = None,
    timeout: float = 60,
) -> Any:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params, doseq=True)}"
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "marketing-engineering-skills/1"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    host = urllib.parse.urlsplit(url).netloc
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        detail = " ".join(e.read()[:500].decode("utf-8", "replace").split())
        raise MktError(f"{host} returned an error (HTTP {e.code}): {detail}") from e
    except urllib.error.URLError as e:
        reason = str(e.reason)
        if "403" in reason or "407" in reason or "Tunnel" in reason:
            raise MktError(f"Connections to {host} are not allowed in this environment. Allow the domain (see README)") from e
        raise MktError(f"Could not connect to {host}: {reason}") from e
    except OSError as e:  # timeouts and connection resets while reading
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
        resp = http("POST", url, headers=_google_headers(), body=body) or {}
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
    resp = http("POST", url, headers=_google_headers(), body=body) or {}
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


def _main(argv: Sequence[str] | None = None) -> None:
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    commands = {
        "init-data-repo": _cli_init_data_repo,
        "check": _cli_check,
        "budget": _cli_budget,
        "x-search": _cli_x_search,
        "credentials": _cli_credentials,
    }
    if not argv or argv[0] not in commands:
        print("Usage: python3 mkt_common.py {init-data-repo|check|budget|x-search|credentials} --help", file=sys.stderr)
        sys.exit(2)
    try:
        commands[argv[0]](argv[1:])
    except MktError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    _main()
