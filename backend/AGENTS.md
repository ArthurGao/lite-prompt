# backend — Agent Guide

The Python package `lite_prompt`: git access, sources (local paths, GitHub cache clones), prompt discovery, history,
diff, template variables, token estimates, the FastAPI server and the CLI. Read the root `AGENTS.md` first; this
file adds backend rules. Design: `docs/lite-prompt-design.md` §6–§14.

## Layout (create in P0/P1)

```
backend/
  pyproject.toml              # uv; Python 3.12; deps: fastapi, starlette, uvicorn, pydantic, pydantic-settings,
                              # typer, jinja2, tiktoken; dev: pytest, ruff, mypy (exact)
  src/lite_prompt/
    config.py                 # Settings (LITE_PROMPT_), RepoConfig (.lite-prompt.toml at the ref, tomllib + pydantic)
    git.py                    # the only module that runs git (design §8.6): run(), CatFile batch, timeouts, env
    sources.py                # parse a source, open / clone / fetch, cache dirs, recent list, per-repo lock (§6)
    discovery.py              # rules → prompt set at a sha (design §7)
    history.py                # main-line index, versions, marks, WORKTREE, merge expansion, caches (design §8)
    diff.py                   # pure: line diff + CJK-aware word spans (design §9)
    template.py               # pure: Jinja2 AST walk — variables, attributes, references, filters (design §10)
    tokens.py                 # Counter protocol, TiktokenCounter, FakeCounter (design §11)
    contracts.py              # pydantic response models; the OpenAPI schema comes from these
    errors.py                 # NotFound, NotText, Cloning, FetchFailed, GitTimeout → HTTP codes (design §12)
    server/
      app.py                  # routes; reads through history / discovery only
      guard.py                # loopback Host / Origin guard + write token (adapted from lite-eval server/guard.py)
      run.py                  # refuses a non-loopback bind
      static/                 # frontend build (gitignored, shipped in the wheel)
    cli.py                    # thin: parses arguments, calls the package
  scripts/dump_openapi.py     # writes openapi.json (`--check` runs in pytest)
  scripts/build_frontend.py   # copies frontend/dist into server/static
  openapi.json                # committed
  tests/
    repo_builder.py           # scripted throwaway git repos under tmp_path (commit, rename, tag, merge --no-ff,
                              # merge -s ours, evil merge, delete + re-add, chmod) and bare remotes for clone tests
    unit/                     # diff, template, discovery tables, source parser table, tokens, guard
    integration/              # history, sources (clone / fetch from a local bare repo) and API on real git repos
    e2e/fixture_server.py     # builds a fixture repo and serves it on 8782 for Playwright
```

## Layering

- `git.py` is the only subprocess caller. `sources.py`, `history.py` and `discovery.py` call it; nothing else does.
- Never use `git log --follow` or Jinja's `meta.find_undeclared_variables` (design §8.1, §10: both were checked
  and misbehave on our inputs).
- `diff.py`, `template.py`, `tokens.py` import nothing from the package except `contracts`.
- `server/` validates input against the allow-list (root `AGENTS.md` rule 3) and calls `history` / `discovery`.
- `cli.py` is thin.

## Rules

1. Typed throughout (`mypy --strict` on `src/` and `tests/`).
2. **Diff and template behaviour is specified by hand-written cases first** (design §15 P2 acceptance), then
   implemented. Run only those while iterating: `uv run pytest tests/unit -k diff`.
3. **History tests use real git** in `tmp_path` repos built by `tests/repo_builder.py`, with a fixed author and
   `GIT_AUTHOR_DATE` / `GIT_COMMITTER_DATE` so results are deterministic, and with `HOME` / `GIT_CONFIG_GLOBAL`
   pointed at the tmp dir so the owner's git config does not leak in.
4. **Read-only check**: one integration test walks every endpoint against a repo and asserts `.git/` (every file's
   bytes and mtime) is unchanged.
5. Every git call has a timeout (10 s default); tests about timeouts set their own.
6. After changing a route or a response model: `uv run python scripts/dump_openapi.py`, then
   `pnpm -C ../frontend generate-client`, and say so.

## Commands

```
uv sync --locked --all-extras
uv run pytest
uv run ruff check && uv run ruff format --check && uv run mypy
uv run python scripts/dump_openapi.py
uv run liteprompt list SOURCE
uv run liteprompt view [SOURCE]         # http://127.0.0.1:8780
```
