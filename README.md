# lite-prompt

A read-only viewer for the AI prompts kept in a git repository. Open a GitHub repo or a local clone and it lists the
prompt files, shows each prompt's versions (one per change that reached the main line, with release tags), and
compares any two versions with word-level highlights (Chinese-aware), template-variable changes and a token
estimate.

It never writes to your repository. Optionally (`[review]` in the deploy config) a model reviews the
strings it is unsure about — through an API key or the owner's llm-gateway, cached forever, with a daily cap.

```
liteprompt view ArthurGao/lite-rag   # cloned into ~/.cache/lite-prompt
liteprompt view ../lite-rag          # a local clone, uncommitted edits included
liteprompt view                      # from P6: home page with open box + recent repos
```

Served (a few people behind Caddy with one password): see [`deploy/README.md`](deploy/README.md).

```
liteprompt serve --config lite-prompt.toml   # in the container; Caddy in front
```

Demo: **https://lite-prompt.vercel.app** (public, read-only). First repo: [ppmai-prompts-sim](https://github.com/ArthurGao/ppmai-prompts-sim), a simulated prompt history built for the demo (renames, a merged PR, release tags, a variable rename, Chinese edits, a model upgrade, a rollback); then four of the owner's own repos.

Status: **P0–P5b done** — prompts, versions with release marks, the working copy, any-two-version diffs (word
level, Chinese-aware), template variables, token estimates, GitHub sources and a served deployment behind Caddy
(`deploy/`). Next: the home page, merge expansion and polish (P6); see
[`docs/lite-prompt-design.md`](docs/lite-prompt-design.md) §15.

## Run from source

```
cd backend && uv sync --locked
uv run python scripts/build_frontend.py      # needs Node 22 + pnpm 10; copies the page into the package
uv run liteprompt view ../../lite-rag        # http://127.0.0.1:8780
```

Checks: `backend/`: `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest`;
`frontend/`: `pnpm typecheck && pnpm lint && pnpm test && pnpm e2e`.
