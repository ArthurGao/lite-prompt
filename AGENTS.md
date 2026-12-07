# lite-prompt — Agent Guide

lite-prompt is a **read-only viewer for the AI prompts kept in a git repository**: you open one repo (a GitHub
`owner/repo`, cloned into lite-prompt's cache, or a local clone), it finds the prompt files (and, since P7a, prompts
written as strings in C# / Python / TS / JS code), reads their history
from git, and serves a local page that lists prompts, shows each one's versions (one per change that reached the
main line, with release tags), and diffs any two versions with word-level highlights, template-variable changes and
a token estimate. It never writes to the user's repository. It calls a model, through lite-model, in two places
only: the review of uncertain prompts in code when an index is built (P7b), and the prompt assistant (P9, design §20)
— in served mode only for a request carrying a valid access code, within fixed daily budgets. Visitors can also edit
drafts (P9, §21) that live only in their browser.

This file is the shared guide for every coding agent (a local, untracked `CLAUDE.md` may import it). `backend/` and `frontend/` each have
their own guide that adds folder-specific rules.

Naming: repo `lite-prompt`, Python package `lite_prompt`, CLI `liteprompt`, env prefix `LITE_PROMPT_`, viewer port
8780 (Vite dev 8781, e2e backend 8782).

## Repository layout

```
backend/    Python package lite_prompt (uv): git access, sources (local / GitHub cache clones), discovery, history,
            diff, template variables, tokens, FastAPI server, CLI
frontend/   Viewer SPA (pnpm): home (open + recent), repo page (prompts · versions · content), compare
deploy/     P5: Dockerfile, compose (lite-prompt + Caddy), Caddyfile, examples, Oracle VM steps (design §17)
docs/       lite-prompt-design.md — read before writing code
```

The only contract between backend and frontend is the backend's OpenAPI spec (`backend/openapi.json`); the
frontend generates its client from it. The frontend build is copied into the Python package, so
`liteprompt view` needs no Node.

## Sources of truth (highest first)

1. `docs/lite-prompt-design.md` — §2 goals / non-goals / anti-goals, §6 opening a repo, §7 discovery, §8 history,
   §9 diff, §10 template variables, §11 tokens, §12 API, §13 security, §14 look, §15 stages and acceptance,
   §17 served mode and deployment.
2. Project KB `/Users/arthurgao/Docs/Knowledgebase/projects/lite-prompt/` (created in P0) — decisions, findings.
   Write to the KB with the `kb-maintain` skill.

If a change must contradict the design, update the design in the same change and say why in the commit.

## Current stage

**P0–P5b done (2026-12-07)**: history, marks, working copy, diff, template variables, tokens, GitHub sources,
served mode, split deployment; live as a public demo — page `https://lite-prompt.vercel.app`, API on the
`cairn-demo` Oracle VM (`~/lite-prompt/deploy`, own Caddy; design §15 stage records, §17.6). **P7a done
(2026-12-07)**: prompts written as strings in C# / Python / TS / JS code are found, listed with file, line and symbol,
and get versions and diffs (design §18). **P7b / P7c done (2026-12-07)**: uncertain candidates reviewed by a
model through lite-model (`[review]`; the demo uses the VM's llm-gateway over the host network,
`deploy/compose.gateway.yaml`); the demo repo carries prompts in a C# service and a TS add-in. **P8 done
(2026-12-07)**: the home page opens any public GitHub repo (`POST /api/repos`; served mode with `[open] enabled`,
anonymous clones, the limits of design §19.2, no model review for visitor repos). **P9 done (2026-12-08)**: P9a
drafts kept in the browser (edit, new prompt, compare, patch; design §21), P9b a model assistant behind access codes
(`[assist]`, Review this change / Suggest improvements, budgets, stored answers; design §20), P9c both together
(the assistant on drafts, Use as draft); the demo's `[assist]` steps are in `deploy/README.md`. Next: P6 merge
expansion, polish and release.

## Rules

1. **Read-only for the user's repos.** No code path writes to a local repository the user opened: no `fetch`,
   `checkout`, `add`, config or hook changes, and every git call runs with `GIT_OPTIONAL_LOCKS=0` (design §8.6). A test
   asserts its `.git/` is byte- and mtime-identical after a full API walk. `clone` / `fetch` run only in lite-prompt's
   own cache clones under `~/.cache/lite-prompt/repos/`.
2. **`git.py` is the only module that runs git.** Argument lists only, never a shell; paths after `--`; revisions
   passed to git are validated shas, never user-supplied ref names; every call has a timeout. A GitHub source is
   parsed by `sources.py` and the clone URL is built by lite-prompt, never taken from the request (design §6, §13).
3. **Allow-list at the API boundary** (design §13): `at` must be a snapshot this process resolved for the repo, a
   `path` must be in the discovered prompt set (or a historical path of one), a `rev` must be `WORKTREE` or a sha in
   that prompt's version list. Unknown → 404 before any git call.
4. **Diff and template logic are pure functions** (`diff.py`, `template.py`): no git, no I/O, tested with
   hand-written cases. The frontend renders what the API returns; it never computes a diff.
5. **Estimates are labelled as estimates.** Token counts are "≈ tokens (o200k)"; a missing tokenizer shows "—" with
   a reason, never 0.
6. **Never hide a change.** Whitespace-only and newline-style changes are flagged and shown (dimmed at most).
7. **Two modes, never mixed** (design §13, §17). Local mode (default): loopback only — non-loopback bind refused,
   non-loopback Host / Origin rejected. Served mode: only behind Caddy — Host / Origin must be the configured public
   origin and every request must carry the proxy secret; it refuses to start without both. In either mode the
   `POST`s need the page's own Origin and the per-process token.
11. **Deployability**: lite-prompt runs on its own on a small Arm server (Oracle VM, design §17). Nothing may assume
    the developer's machine: no local paths in served mode, secrets only from the environment (`.env` on the host,
    never in the image, the repo or a log), the image builds for linux/arm64.
8. **Tests never touch the network.** History tests build throwaway repos under `tmp_path` with real `git`; clone
   tests clone a local bare repo through `LITE_PROMPT_GITHUB_BASE`; token tests use the fake counter; code-prompt
   history tests use the fake scanner (`tests/fake_scanner.py`), scanner tests the real one on snippets. Model calls
   (the P7b review, the P9 assistant) only through lite-model's `FakeModel` in tests.
9. **No customer material, real names or keys** in fixtures. Fixture repos use made-up prompts and authors.
10. **Dependencies**: lite-prompt is an app, not a library: exact pins in `uv.lock` / `pnpm-lock.yaml`, every run
    uses `uv sync --locked` / `pnpm install --frozen-lockfile`. Verify third-party APIs (FastAPI, Jinja2 `meta`,
    tiktoken, TanStack) in the installed source or context7, never from memory.

## Local environment

| What | Where |
| --- | --- |
| Viewer | `127.0.0.1:8780` (`liteprompt view [SOURCE]`) |
| Cache | `~/.cache/lite-prompt/` (GitHub cache clones, recent list, tiktoken encoding) |
| Vite dev server | `127.0.0.1:8781` (`pnpm dev`, proxies `/api` to 8780) |
| e2e backend | `127.0.0.1:8782` (started and stopped by `pnpm e2e`) |
| Ports | before using or freeing one: `lsof -ti tcp:<port> -sTCP:LISTEN` + `ps -o command= -p <pid>`; never kill a listener you did not start; ports are registered in `KB/global/machine/ports.md` |

## Commands

Backend (from `backend/`):

```
uv sync --locked --all-extras
uv run pytest
uv run ruff check && uv run ruff format --check && uv run mypy
uv run python scripts/dump_openapi.py   # after any route or response model change
uv run liteprompt view [SOURCE] [--ref REF] [--include GLOB] [--exclude GLOB] [--tag-pattern PAT]
                                        # SOURCE: a local path or owner/repo; none = home page
uv run liteprompt list SOURCE           # the discovered prompts, for checking a repo's config
```

Frontend (from `frontend/`; Node 22, pnpm 10):

```
pnpm install --frozen-lockfile
pnpm generate-client                    # after openapi.json changes
pnpm typecheck && pnpm lint && pnpm test && pnpm build
pnpm e2e                                # Playwright against the fixture backend on 8782
pnpm dev                                # 127.0.0.1:8781 against a running `liteprompt view`
```

## Workflow

1. Work stage by stage (design §15). Each stage ends with every check green; **every new test seen red once**
   (break the line under test, see the key assertion fail, restore). Diff before every check and commit so a
   mutation is never left behind.
2. Definition of done: backend ruff, ruff format, mypy (strict), pytest pass; frontend typecheck, lint, test, build,
   e2e pass when the stage touches it; acceptance items in design §15 covered by tests; design updated if behaviour
   changed.
3. Conventional Commits (`feat(diff): …`). All code-facing text (comments, commits, logs) and docs in English;
   Chinese only as examples or test data.
4. Run tests, read the summary line, and only then commit — never `pytest | tail && git commit`.
5. **Stage close-out — after a stage passes its checks, before its commit and before the next stage starts:**
   1. `/simplify` on the stage's full diff; apply the fixes.
   2. Independent read-only Codex review of the same diff, from the repo root:
      `codex exec -s read-only -o <out.md> "Review \`git diff <commit before the stage>\` (includes uncommitted
      changes) … report severity, file:line, scenario, fix" < /dev/null` (`< /dev/null` matters: with a piped stdin
      `codex exec` waits for it to close and hangs in a background shell). If Codex is unavailable, say so.
   3. Fix every finding that holds up — a bug gets a failing regression test first. A rejected finding is written
      down with the reason (design §15 stage record); never silently dropped.
   4. Re-run every check, then report and commit. Append the stage record to design §15.
6. Git: `git add <paths>` only, never `-A` / `.`; push with a bare `git push`, never naming a remote. Commit and push
   only with the owner's go-ahead.

## Glossary

| Term | Meaning |
| --- | --- |
| Source | What the user typed: a local path or a GitHub `owner/repo` |
| Repo | The opened repository: the local clone, or lite-prompt's cache clone of a GitHub source (`repo_id`) |
| Ref | The commit-ish whose history is shown |
| Snapshot | The ref resolved to a sha; history requests name it (`at`), the page moves only on refresh |
| Prompt | A tracked text file at the ref matching the discovery globs |
| Main line | The ref's first-parent chain |
| Version | A main-line commit (a merged PR counts once) that changed a prompt's content; sha, numbered v1 … vN |
| Blob | Git blob sha of a version's content (equal text ⇒ equal blob) |
| Mark | A release tag (matching `tag_pattern`) shown on the version it contains |
| Working copy | Pseudo-version `WORKTREE`: uncommitted on-disk edits of a prompt (local sources only) |
