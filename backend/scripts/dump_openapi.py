"""Write the API's OpenAPI spec to backend/openapi.json, the frontend's only contract (frontend
`pnpm generate-client` reads it). `--check` exits 1 when the file is stale; the test suite runs the
check, so a route change without a regenerated spec fails CI. Adapted from lite-eval's."""

import json
import sys
from pathlib import Path

SPEC = Path(__file__).resolve().parents[1] / "openapi.json"


def spec() -> str:
    from lite_prompt.server.app import create_app
    from lite_prompt.sources import Repos

    app = create_app(Repos(), token="-", static_dir=None, origins=set())
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str]) -> int:
    current = spec()
    if "--check" in argv:
        if not SPEC.exists() or SPEC.read_text(encoding="utf-8") != current:
            print(f"{SPEC} is stale: run `uv run python scripts/dump_openapi.py`")
            return 1
        return 0
    SPEC.write_text(current, encoding="utf-8")
    print(f"wrote {SPEC}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
