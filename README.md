# lite-prompt

A read-only viewer for the AI prompts kept in a git repository. Open a GitHub repo or a local clone and it lists the
prompt files, shows each prompt's versions (one per change that reached the main line, with release tags), and
compares any two versions with word-level highlights (Chinese-aware), template-variable changes and a token
estimate.

It never writes to your repository and never calls a model.

```
liteprompt view ArthurGao/lite-rag   # from P4: cloned into ~/.cache/lite-prompt
liteprompt view ../lite-rag          # a local clone (uncommitted edits shown from P2)
liteprompt view                      # from P4: home page with open box + recent repos
```

Status: **P0** — the server, guard, CLI and an empty Console page that lists the open repository. Prompts,
versions and diffs come in P1–P3; see [`docs/lite-prompt-design.md`](docs/lite-prompt-design.md) §15.

## Run from source

```
cd backend && uv sync --locked
uv run python scripts/build_frontend.py      # needs Node 22 + pnpm 10; copies the page into the package
uv run liteprompt view ../../lite-rag        # http://127.0.0.1:8780
```

Checks: `backend/`: `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest`;
`frontend/`: `pnpm typecheck && pnpm lint && pnpm test && pnpm e2e`.
