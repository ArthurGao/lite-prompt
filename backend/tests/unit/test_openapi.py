import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "dump_openapi.py"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dump_openapi", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["dump_openapi"] = module
    spec.loader.exec_module(module)
    return module


def test_openapi_is_current() -> None:
    """A route or response-model change without a regenerated openapi.json fails here."""
    assert load().main(["--check"]) == 0


def test_operation_ids() -> None:
    spec = json.loads(load().spec())
    ids = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert ids == {
        "health",
        "listRepos",
        "getRepo",
        "listPrompts",
        "listVersions",
        "getContent",
        "getDiff",
    }
