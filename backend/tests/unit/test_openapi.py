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
        "getInfo",  # P8 (design §19.1)
        "listRepos",
        "openRepo",  # P8
        "getRepo",
        "refreshRepo",
        "listPrompts",
        "listVersions",
        "getContent",
        "getDiff",
        "draftDiff",  # P9 (design §21.3)
        "draftAnalyze",
        "draftPatch",
        "checkAssistCode",  # P9 (design §20.4)
        "askAssistant",
    }


def test_errors_are_declared_once_in_the_envelope() -> None:
    """Every operation documents 4XX / 5XX as ErrorBody, so the generated client types errors;
    FastAPI's HTTPValidationError never appears."""
    spec = json.loads(load().spec())
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            responses = op["responses"]
            for status in ("4XX", "5XX"):
                ref = responses[status]["content"]["application/json"]["schema"]["$ref"]
                assert ref == "#/components/schemas/ErrorBody", (path, method, status)
            assert "422" not in responses, (path, method)
    assert "HTTPValidationError" not in spec["components"]["schemas"]
