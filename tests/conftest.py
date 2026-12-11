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


def write(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path
