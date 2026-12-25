import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))

import mkt_common as mc  # noqa: E402


def load_script(skill: str, name: str):
    """Load skills/<skill>/scripts/<name>.py as a module (the lib/ copy of mkt_common is used)."""
    path = ROOT / "skills" / skill / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{skill.replace('-', '_')}_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _utc():
    mc.set_timezone(None)
    yield
    mc.set_timezone(None)


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    """No real sleeping (retries, polite page delays) and no state shared between tests."""
    waits = []
    monkeypatch.setattr(mc, "_sleep", waits.append)
    mc._robots_cache.clear()
    mc._last_request_at.clear()
    return waits


@pytest.fixture
def data_repo(tmp_path):
    root = tmp_path / "data"
    root.mkdir()
    mc.init_data_repo(root, None, "JPY")
    return root


@pytest.fixture
def product(data_repo):
    """A product initialised by mkt-00-context."""
    init = load_script("mkt-00-context", "init_product")
    init.init_product(data_repo, "demo")
    return data_repo / "products" / "demo"


class FakeWeb:
    """Stands in for urllib.request.urlopen in page fetching: {url: (status, body, content_type[, final_url])}."""

    def __init__(self, pages: dict):
        self.pages = pages
        self.requests: list[str] = []

    def __call__(self, req, timeout=None):
        import email.message
        import io
        import urllib.error

        url = req.full_url
        self.requests.append(url)
        if url not in self.pages:
            raise urllib.error.HTTPError(url, 404, "Not Found", email.message.Message(), io.BytesIO(b""))
        status, body, ctype, *rest = self.pages[url]
        if isinstance(status, Exception):
            raise status
        if status >= 400:
            raise urllib.error.HTTPError(url, status, "error", email.message.Message(), io.BytesIO(b""))
        return _FakeResponse(body.encode("utf-8") if isinstance(body, str) else body, status, ctype, rest[0] if rest else url)


class _FakeResponse:
    def __init__(self, data: bytes, status: int, ctype: str, final_url: str):
        self.data, self.status, self.final_url = data, status, final_url
        self.headers = {"Content-Type": ctype}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.data if n is None or n < 0 else self.data[:n]

    def geturl(self):
        return self.final_url


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path
