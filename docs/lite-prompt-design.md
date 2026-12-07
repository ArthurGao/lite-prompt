# lite-prompt — Design

Status: **design approved by the owner (2026-12-07)**, revised the same day after the Codex review of the whole
plan (§15 review records). No code yet. Stage plan in §15.

## 1. What it is and why

lite-prompt is a **read-only viewer for the AI prompts kept in a git repository**. You open one repository — a
GitHub repo (`ArthurGao/lite-rag`) or a local clone (`../lite-rag`) — and it finds the prompt files, reads their
history from git, and serves a local web page where you can:

- list every prompt in the repo,
- see each prompt's versions (one per change that reached the main line), with message, author, date and the
  release tags that contain it,
- read any version, and
- compare **any two versions** (not only neighbours), with a diff built for prose, plus what changed in the
  template's variables and its size in tokens.

Why: in this workspace prompts already live in git next to the code that uses them (lite-rag
`src/lite_rag/prompts/*.j2`, lite-mem `src/lite_mem/prompts/*.j2`, lite-eval `backend/src/lite_eval/prompts/`,
llm-steward `backend/src/llm_steward/prompts/`, lite-cache `src/lite_cache/verifier_prompt_v*.txt`). Git already
records every version and every change is reviewed with the code; what is missing is a comfortable way to *look*
at a prompt's history. `git log -p` shows line diffs, which mark a whole paragraph changed when one word moved,
says nothing about a `{{ variable }}` a caller must now pass, and is awkward for "what changed between the
released version and today". lite-prompt adds that view and nothing else.

Owner decisions (2026-12-07):

- One repository at a time; **read-only** (editing stays in the IDE and git, so prompts keep being reviewed with
  code).
- The feature set in §2 as proposed.
- **Entry: both a GitHub repo and a local path** (§6).
- **A version is a change that reached the main line** (first-parent history, §8).
- **Look: A · Console** — light, dense, the lite-eval Viewer's family (§14; mockups in the artifact
  "lite-prompt — style options").
- **GitHub repo `ArthurGao/lite-prompt`, public**, created in P0 with CI.
- **Deployable on its own** (2026-12-07), e.g. on the owner's Oracle Cloud VM, for **a few people behind Caddy
  (HTTPS + one shared password)**; a deployment shows **only the repos its config lists** (§17).

## 2. Goals, non-goals, anti-goals

### Goals

| # | Goal | Stage |
| --- | --- | --- |
| G1 | Open a repo from a local path (CLI; the home page's box in P6) | P1 |
| G2 | Open a repo from GitHub (`owner/repo` or its URL): cloned into lite-prompt's cache, refreshed on demand | P4 |
| G3 | Find the prompt files of the repo (default rules, overridable per repo) | P1 |
| G4 | Each prompt's version history on the main line, following renames | P1 |
| G5 | Read any version's full text | P1 |
| G6 | Release marks: which tags (configurable pattern) contain which version | P2 |
| G7 | Diff any two versions: line diff with **word-level highlights** inside changed lines (CJK-aware) | P3 |
| G8 | Compare two *different* prompt files (lite-cache's `verifier_prompt_v1.txt` vs `_v2.txt`) | P3 |
| G9 | Template variable diff: variables and attributes added / removed, includes | P3 |
| G10 | Token estimate per version and its change | P3 |
| G11 | Uncommitted edits shown as a "working copy" pseudo-version (local paths only) | P2 |
| G12 | Home page: open box + recently opened repos (local mode) | P6 |
| G13 | Expand a merge version into the branch commits behind it | P6 |
| G14 | **Served mode**: run behind a reverse proxy on a server, showing the repos a deploy config lists, refreshed on a timer (§17) | P5 |
| G15 | **Deployment kit**: a Docker image (arm64 + amd64), a compose file with Caddy (HTTPS, basic auth), steps for the Oracle VM (§17) | P5 |

### Later (each needs the owner's go-ahead)

- Render a template with sample variables and diff the rendered text.
- Link versions to lite-eval runs (lite-eval records `prompt_version`): "did this change make scores better".
- Branch picker in the UI (P0–P6: the ref is chosen when the repo is opened).
- Per-user accounts (GitHub OAuth) for a served deployment; P5 has one shared password at the proxy.
- A published container image (GHCR); P5 builds the image on the target host.
- Placeholder syntaxes other than Jinja2 (`{name}` for `str.format`, `$name`).

### Non-goals

- **Editing, committing, opening PRs.** Read-only, decided by the owner. Drafts (§21) are edited in the browser and
  never reach a repository.
- Comparing prompts across two repositories.
- Prompts embedded in code as string literals (glassdesk's `agent.py`). Only files.
- Serving prompts to applications at runtime (no Langfuse-style fetch API).
- Calling any model, except the review of prompts in code (§18.3) and the assistant (§20, behind a code in served
  mode). Both go through lite-model.
- Git hosts other than GitHub for remote sources (a local clone of anything still works).
- In served mode: opening a repo the deploy config does not list, local paths, or per-user permissions — everyone
  who knows the password sees every listed repo.

### Anti-goals (would make it a failure even if it works)

- It writes to **the user's** repository in any way (index, refs, config, hooks, lock files). Cache clones under
  `~/.cache/lite-prompt/` are lite-prompt's own and are the only repos it fetches into.
- A diff that says "changed" for a whole paragraph when one word changed, or hides a whitespace-only change.
- An API that can be made to read a file outside the prompt set, run an arbitrary `git` argument, or clone an
  arbitrary URL.
- A token number shown as exact when it is an estimate.
- A served deployment reachable without the proxy's password, or a GitHub token that ends up in a URL, a log, a
  page, `.git/config` or the image.
- Work-in-progress commits from a feature branch numbered as versions (the owner chose main-line versions).

## 3. Constraints

- Workspace conventions: Python 3.12 + uv (backend), Node 22 + pnpm 10 (frontend), English for docs and code-facing
  text, Conventional Commits, stage close-out (simplify → Codex review → fixes → re-run checks).
- The stack and look mirror lite-eval's Viewer (FastAPI, React + Vite + TS, TanStack Router + Query, Tailwind 4,
  Radix, OpenAPI-generated client). Nothing imports lite-eval; the pieces worth sharing (loopback guard, write
  token) are copied with a pointer to their origin.
- Local mode (the default) is loopback only. Ports: **8780** viewer (API + built SPA), **8781** Vite dev, **8782**
  Playwright e2e backend. Registered in `KB/global/machine/ports.md` in P0. Served mode (§17) listens only on the
  container network, reached through Caddy.
- Deployable on a small Arm server: the owner's Oracle Cloud Always Free A1 has 1 OCPU / 6 GB left after AdForge's
  VM was terminated (`KB/global/accounts/oracle-vm/`); the image must build for arm64 and stay well under 1 GB RAM
  for a handful of repos. Which VM it runs on (a new one, or beside cairn-demo's Caddy) is decided at deploy time
  — a new instance or a resize costs money only beyond Always Free; ask first.
- Git is the system `git` (≥ 2.40; machine has 2.55), invoked as a subprocess with an argument list, never a shell.
- Tests never touch the network: history tests build throwaway repos under `tmp_path`; clone tests clone from a
  local bare repo through a test-only base URL (§12).
- Public repository, Apache-2.0 licence (as lite-eval). No customer material, real names or keys in fixtures.

## 4. Approaches considered

| | A. git CLI on a clone (**chosen**) | B. GitHub REST/GraphQL API | C. Static site generated in CI |
| --- | --- | --- | --- |
| How | backend runs `git log` / `cat-file` on a local clone; a GitHub source is cloned into a cache first | backend calls api.github.com per file / commit | a script renders every version and diff to HTML, published to Pages |
| Pros | fast, offline after clone, private repos via the user's own git credentials, sees uncommitted edits, any ref | no clone | no server |
| Cons | first open of a GitHub repo waits for a clone (partial clone, blobs on demand) | token, rate limits (`/commits?path=` paginates per file), no working copy, slow for "any two versions" | any-two-versions compare needs n² pages or a JS diff engine; no working copy; the owner asked for backend + frontend |

A covers both entry kinds with one code path (a GitHub source is just a clone lite-prompt owns). Also rejected:
libgit2 bindings (`pygit2`) — the CLI is installed everywhere, its rename detection (`-M`) is the reference
behaviour, and the call count per page is small.

## 5. Concepts

| Term | Meaning |
| --- | --- |
| Source | What the user typed: a local path, or a GitHub `owner/repo` / `https://github.com/owner/repo[.git]` |
| Repo | The opened git repository: the local clone itself, or lite-prompt's cache clone of a GitHub source. `repo_id` = first 16 hex of sha256 of the canonical source; a second source with the same id is refused (never aliased) |
| Ref | The commit-ish whose history is shown; local: `HEAD` (or `--ref`); GitHub: the remote's default branch (`origin/HEAD`) |
| Snapshot | The ref resolved to a sha. `GET /api/repos/{id}` returns the current one; every history request names the snapshot it reads (`at=<sha>`), so a branch moving between two requests never mixes histories. The page moves to a newer snapshot only on refresh (and says when the ref has moved) |
| Prompt | A tracked file at the snapshot that matches the discovery rules (§7); identified by its path at the snapshot |
| Main line | The ref's first-parent chain |
| Version | A commit on the main line whose diff against its first parent changed the prompt's blob (§8). Identified by sha; numbered `v1` (oldest) … `vN` |
| Blob | The git blob sha of a version's content (equal text ⇒ equal blob) |
| Mark | A tag matching `tag_pattern`, shown on the version it contains (§8) |
| Working copy | Pseudo-version `WORKTREE`: uncommitted on-disk edits of a prompt (local sources, ref = checked-out `HEAD`) |

Version numbers are positions, not identities: a rewrite of history renumbers them. URLs and the API use shas.

## 6. Opening a repository

Two ways in, same result (a `repo_id` the rest of the API is scoped to):

- **CLI**: `liteprompt view [SOURCE] [--ref REF] [--port 8780]`. With a source, the browser opens straight on that
  repo; without one, on the home page.
- **Home page** (G12): one input that accepts a local path or a GitHub source, plus the recently opened repos
  (`~/.cache/lite-prompt/recent.json`: source, repo_id, last opened; at most 20).

**Local path**: resolved to an absolute path; must be inside a git work tree (`git rev-parse --show-toplevel`);
the top level is the repo. Ref default `HEAD`.

**GitHub source**: parsed strictly — `^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$` after stripping an
optional `https://github.com/` prefix and `.git` suffix, and the repo name must not be `.` or `..`. The canonical
source is lower-cased (GitHub names are case-insensitive), so `ArthurGao/Lite-Rag` and `arthurgao/lite-rag` are one
repo. lite-prompt **builds** the clone URL itself (`https://github.com/<owner>/<repo>.git`); the user's text is never
passed to git as a URL. The cache path is resolved and must stay under `~/.cache/lite-prompt/repos/github.com/`.

- First open: `git clone --filter=blob:none --no-checkout <url> ~/.cache/lite-prompt/repos/github.com/<owner>/<repo>`
  (partial clone: commits and trees now, blobs fetched on demand when a version is read). Progress is reported to
  the page (the open call returns `cloning`; the page polls `GET /api/repos/{id}`).
- Refresh (button, and on open when older than 10 minutes): `git fetch --prune origin` in the cache clone, then
  `git remote set-head origin --auto`.
- Credentials: whatever the user's git already uses for `https://github.com` (credential helper / `gh auth`).
  `GIT_TERMINAL_PROMPT=0`, so a private repo without credentials fails with a clear message instead of hanging.
- Transport is restricted with `GIT_ALLOW_PROTOCOL=https` (tests: `file`, §12).
- No working copy for GitHub sources (there is no checkout).

Only one clone or fetch runs per repo at a time (a lock per cache dir); a second request waits for it.

## 7. Discovery

A prompt is a file that is **tracked at the snapshot**, is a regular file (mode `100644` / `100755`, not a symlink
or submodule), matches an include glob, matches no exclude glob and has an extension in `extensions`. Listing reads
**no blob contents and no sizes** (on a partial clone either would download every prompt). Size and text are checked
when a version is read: over 1 MB, or a NUL byte in the first 8 KB, makes that version unreadable (422 `too_large` /
`not_text`), and the page says so instead of showing it. **Since P7a** this holds for prompt files only: source files
the `[code]` rules select are read to be scanned (§18.1) — once per blob, cached; on a GitHub cache clone their
missing blobs are fetched in one request first (§18.7).

Defaults:

```toml
include = ["**/prompts/**", "**/Prompts/**", "**/*.prompty", "**/skprompt.txt"]
exclude = ["**/.venv/**", "**/node_modules/**", "**/__pycache__/**"]
extensions = [".j2", ".jinja", ".jinja2", ".md", ".markdown", ".txt", ".prompt", ".tmpl",
              ".yaml", ".yml", ".json", ".toml", ".xml", ".prompty"]
tag_pattern = "v*"
```

The extension list keeps `prompts/__init__.py` (lite-rag's filter code) out by default. `Prompts/`, `*.prompty`
(Microsoft Prompty) and `skprompt.txt` (Semantic Kernel plugins) were added on 2026-12-07 so a .NET repo needs no
config (globs are case-sensitive). A repo overrides any key
in `.lite-prompt.toml` at its root, read **at the ref sha** (`git cat-file`, never the working tree); the CLI may
override for a local source (`--include`, `--exclude`, `--tag-pattern`; CLI wins). For lite-cache:
`include = ["src/lite_cache/verifier_prompt_*.txt"]`. A config that fails validation is reported on the page
(file, message) and the defaults are used.

The list comes from `git ls-tree -r -z <sha>` (mode, type, blob and path in one call; **not** `--long`, whose sizes
need the blobs), filtered in Python (glob matching with `**` segments in `discovery.py`, tested against a table of
paths). A P4 test runs discovery on a blobless partial clone with `GIT_NO_LAZY_FETCH=1` set, which fails any call
that would fetch a blob.

The prompt list shows, per prompt: path, number of versions, date of the last change, latest mark, and a
"modified" badge when the working copy differs.

## 8. History

### 8.1 Versions: one main-line pass per ref sha

All prompts' histories come from **one** pass over the main line, cached per ref sha:

```
git log --first-parent --diff-merges=first-parent -M --raw -z --no-abbrev \
        --format=%x1e%H%x1f%P%x1f%an%x1f%aI%x1f%s <sha>
```

- Verified 2026-12-07 on git 2.55 with a scripted repo (create, edit, rename + edit, mode-only, `--no-ff` merge of
  two branch commits, `merge -s ours`, evil merge, delete, re-add): the output below lists exactly the versions this
  section describes.
- `--first-parent` walks only the main line; `--diff-merges=first-parent` gives every merge's diff against its
  first parent, so **a merged PR is exactly one version** when it changed the prompt. An "evil merge" (content
  differing from both parents) is a version; a side change discarded by `merge -s ours` is not (no diff against
  the first parent).
- `--raw` gives, per changed file, old and new blob sha and status (`A`, `M`, `D`, `R<score>`, `T`); `-M` detects
  renames. No `--follow` (a single-path heuristic that misbehaves on non-linear history).
- The walk goes newest → oldest, tracking each current prompt path backwards: `M` → a version (new blob);
  `R old→new` → a version if the blob changed (score < 100), and the tracked path becomes `old` for older commits;
  `A` → the first version, history ends there; `T` (type change) or a mode-only change (`M` with equal old and new
  blob) → not a version.
- **Delete and re-add at the same path**: walking backwards, the re-add (`A`) ends the history, so a prompt's
  history starts at its most recent addition. The page says "history starts at <sha> (added)". Earlier, unrelated
  content at that path is not shown.
- Cost: one subprocess, O(main-line commits × changed files). The parsed index (for every prompt: list of
  `(sha, path_at_sha, blob, author, date, subject, is_merge)`) is cached per snapshot (LRU, 8 entries). For very
  large repos the pass can be limited to the prompt directories once discovery has run (pathspec = the parents of
  the discovered paths plus their rename sources) — an optimisation left to the builder, guarded by the same tests.

### 8.2 Content

Content is read with one long-lived `git cat-file --batch` process per request (input: blob shas from the index).
In a partial clone, `cat-file` fetches missing blobs on demand; that is a write to lite-prompt's own cache clone
only.

### 8.3 Marks (release tags)

`git for-each-ref --format=%(refname:short)%00%(objectname)%00%(*objectname) refs/tags/` filtered by
`tag_pattern`; the peeled commit is used for annotated tags. Tags not reachable from the snapshot are ignored.

Marks are computed **per tag, not per prompt**, once per snapshot (as built in P2; the first design's binary
search with `merge-base --is-ancestor` measured 16 ms per call — 700 calls, 11.6 s — and was replaced):

1. **Reachable tags**: one `git for-each-ref --merged=<snapshot> refs/tags/` call (filtered by `tag_pattern`).
2. **Anchor**: for each tag commit `T`, the newest main-line commit `A(T)` that is an ancestor of `T`. A tag on the
   main line is its own anchor (a set lookup in the index). For the off-line tags, one
   `git rev-list --parents --stdin` over their ancestry feeds a memoised walk to the first main-line commit.
3. **Per prompt, no subprocess**: the mark goes on the newest version at or before `A(T)` in main-line order; none
   when the prompt's history starts after `A(T)`.
4. **Tag differs**: for off-line tags only, one `git cat-file --batch-check` process answers `T:<path at that
   version>` for every (tag, prompt) pair; a blob different from the version's means the tag was cut on a branch
   that changed the prompt, and the mark says "tag differs from v<N>".

Acceptance includes a timing bound on a synthetic repo (§15 P2).

### 8.4 Working copy (G11)

Only for local sources whose ref resolves to the checked-out `HEAD`.
`git status --porcelain=v2 -z --untracked-files=no -- <prompt paths>` (with `GIT_OPTIONAL_LOCKS=0`, so no index
refresh is written, and `core.fsmonitor=false`, §8.6) lists modified and deleted prompts; it applies the repo's own
eol / filter configuration, so a clean `git status` never shows "modified". A modified prompt gets a `WORKTREE` version on top (content read from
disk); a deleted one is shown as "deleted in working copy".

### 8.5 Merge expansion (G13, P6)

On request, a merge version lists the branch commits that changed the prompt:
`git log --format=… <merge>^1..<merge>^2 -- <path at merge>`. They are shown under the merge, not numbered, and can
be opened and compared like versions.

### 8.6 Read-only and bounded git

Every call: argument list, `--no-pager`, `-c core.quotepath=off`, `-c core.fsmonitor=false`,
`GIT_OPTIONAL_LOCKS=0`, `GIT_TERMINAL_PROMPT=0`, `GIT_ALLOW_PROTOCOL=https`, a timeout (10 s; clone and fetch
300 s). For the user's local repos lite-prompt runs no command that writes; `clone` / `fetch` / `remote set-head`
run only in its cache clones.

**Repository-configured commands.** A repo's own `.git/config` can name programs git runs (fsmonitor hooks, filter
drivers, textconv, external diff, credential helpers). Policy:

- *Local sources* are repos the user already runs git in, so lite-prompt runs nothing their own `git log` /
  `git status` would not, and switches off what a read never needs: `core.fsmonitor=false` on every call,
  `--no-ext-diff --no-textconv` on every diff-producing call, and only `cat-file --batch` (no `--filters`,
  `--textconv`) for content. `git status` (§8.4) still applies the repo's eol and clean filters — that is what
  makes "modified" agree with the user's own `git status`.
- *GitHub sources* are lite-prompt's own clones: `.git/config` is written by `clone`, never copied from the remote;
  a `.gitattributes` from the remote can name a filter but no driver exists for it, and the clone is never checked
  out (no smudge).

A fixture repo with a `core.fsmonitor` hook that writes a marker file is part of the P1 read-only test: the marker
must never appear.

## 9. Diff

Computed in the backend (testable, one implementation); the frontend only renders.

Input: two sides, each `(path, rev)` where `rev` is a version sha of that path or `WORKTREE`. Default UI: same
path, previous version vs selected version; any two versions, and two different prompts (G8), selectable.

Algorithm (`diff.py`, pure functions, no git):

1. Normalise newlines (`\r\n` → `\n`) for comparison; flag `newline_style_changed` if they differ.
2. **Line level**: `difflib.SequenceMatcher(None, a_lines, b_lines, autojunk=False)` opcodes.
3. **Word level** inside each `replace` block: tokenise both blocks and run SequenceMatcher on tokens. Tokens: a run
   of word characters (`\w+`: Latin, digits, `_`) except CJK, **each CJK ideograph / kana / hangul character on its
   own** (Chinese prompts have no spaces; a run would make every change whole-sentence), a run of whitespace, and
   every other character alone. Spans map back to lines so the UI can highlight inside each line. When the
   replaced blocks are very unequal (similarity ratio < 0.3), the block is shown as plain delete + insert without
   inline highlights.
4. Whitespace-only changes are kept and flagged per line (`whitespace_only: true`), never hidden; the UI dims them.
5. Hunks with `context` lines (default 3; `context=-1` returns the full file).
6. Summary: lines added / removed / changed, words added / removed.

Response shape (pydantic, OpenAPI):

```
Diff { left: Side, right: Side, summary: DiffSummary, newline_style_changed, coarse, inline_skipped, hunks: [Hunk],
       variables: VariableDiff, tokens: TokenDelta }
Hunk { left_start, left_len, right_start, right_len, lines: [DiffLine] }
DiffLine { kind: "equal"|"delete"|"insert", left_no?, right_no?, text,
           spans?: [Span{start, end, kind:"equal"|"delete"|"insert"}], whitespace_only }
```

Size bounds: a version over 1 MB is not read (§7). `SequenceMatcher` is quadratic on repetitive input even with
`autojunk=True` (measured in P3: 800 alternating lines took 4.6 s with it off; shuffled lines over 40 s with it on),
so one `diff_texts` call has a **work budget** (about 12M units of scanned range plus visited equal pairs, about 1 s):
each pass tries `autojunk=False` with at most half the remaining budget, then `autojunk=True`, then gives up aligning
and shows the common prefix and suffix around one replace block. `coarse: true` (shown in the UI) means a side has
over 5 000 lines or the budget ran out; the token-level pass is skipped (`inline_skipped`) when a replace block
exceeds 2 000 lines or 50 000 tokens, or the budget ran out. Lines compare with their line ending, so a missing final
newline is a visible whitespace-only change. Acceptance includes a time bound on repetitive near-1 MB inputs (§15
P3). A Myers or patience diff would align repetitive files better; later, if a real prompt needs it.

Views: **side by side** (default) and **unified**, toggled; deep-linkable (`/compare?left=…&right=…`).

## 10. Template variables (G9)

For files whose extension is `.j2`, `.jinja`, `.jinja2`, or that contain `{{` / `{%`: parse each side with
`jinja2.Environment().parse()` and walk the AST with lite-prompt's own visitor. **No code generation**: Jinja's
`meta.find_undeclared_variables` runs the code generator, which raises `TemplateAssertionError` on a filter the bare
environment does not know — lite-rag's prompts use `| material(tag)` and `| attribute`, so it would fail on the
first target repo. `parse()` does not resolve filters, tests or globals.

The visitor reports:

- **variables**: names loaded (`Name` with ctx `load`) that are not bound inside the template — `for` targets,
  `set`, `with`, macro arguments and `loop` are bound;
- **attributes**: dotted chains on variables (`question.text`); a chain on a loop variable is reported against its
  iterable (`for hit in hits` + `hit.title` → `hits[].title`), so a new attribute a caller must provide shows as a
  change;
- **references**: `include` / `import` / `from … import` / `extends` with a constant name; a non-constant one is
  reported as "dynamic include";
- **filters used**, as information (a new custom filter means the host must register it).

Diff result: `added`, `removed`, `unchanged` per category. A side that fails to parse (syntax error, or an
extension tag such as `{% trans %}` that a bare environment does not know) reports the error (line, message) instead
of variables; the text diff still works. A global the host registers (lite-rag's `context`) appears as a variable —
correct from the template's point of view, documented in the UI tooltip.

## 11. Token estimate (G10)

Shown for the version being read (content) and as a delta in the diff header — not in the version list, which
reads no blobs (§7) — labelled **"≈ tokens (o200k)"**, always as an estimate: a
template's source is not what a model receives (variables unrendered, blocks unexpanded).

Counter: `tiktoken` with the `o200k_base` encoding (reasonable on CJK). tiktoken downloads the encoding file on first
use; the backend sets `TIKTOKEN_CACHE_DIR` to `~/.cache/lite-prompt/tiktoken`, and when the file is missing and the
download fails it shows "—" with a reason instead of failing the page (the failure is remembered until restart).
tiktoken downloads with no timeout, so the Docker image fetches the encoding at build time
(`TIKTOKEN_CACHE_DIR=/opt/tiktoken`, §17.4). A `Counter` protocol keeps it swappable; tests
use a deterministic fake counter and never download.

Considered: lite-context's `CharEstimate` (no dependencies, but characters / 3.5 is far off for Chinese text); a
vendor `count_tokens` call (network, cost, model-specific — rejected for a viewer).

## 12. API

FastAPI, JSON, under `/api`. The OpenAPI spec is the only backend/frontend contract (`backend/openapi.json`,
committed, checked in pytest).

| Endpoint | Returns |
| --- | --- |
| `GET /api/repos` | local mode: recently opened repos; served mode: the repos the deploy config lists, with their state |
| `POST /api/repos` `{source, ref?}` | local mode only (405 in served mode): opens (or starts cloning) a repo; returns `{repo_id, state: ready|cloning|error}` |
| `GET /api/repos/{repo_id}` | source, kind (local / github), ref, current snapshot `sha`, branch, state (cloning progress / error), worktree mode, config in effect and where it came from, last fetch time |
| `POST /api/repos/{repo_id}/refresh` | GitHub sources: fetch; both: re-resolve the ref; returns the new snapshot |
| `GET /api/repos/{repo_id}/prompts?at=` | prompt list (§7) at that snapshot |
| `GET /api/repos/{repo_id}/versions?at=&path=` | versions newest first: sha, number, author, date, subject, is_merge, blob, path at that version, marks, tokens; plus `WORKTREE` if any |
| `GET /api/repos/{repo_id}/content?at=&path=&rev=` | text, blob, tokens, variables |
| `GET /api/repos/{repo_id}/diff?at=&left_path=&left_rev=&right_path=&right_rev=&context=` | §9 + §10 + token delta |
| `GET /api/repos/{repo_id}/merge?at=&path=&rev=` | P6: branch commits behind a merge version (§8.5) |
| `POST /api/assist/check`, `POST /api/repos/{repo_id}/assist` | P9: the prompt assistant (§20.4) |
| `POST /api/repos/{repo_id}/draft/{diff,analyze,patch}` | P9: drafts kept in the browser (§21.3) |

A `repo_id` is valid only after the repo was opened in this process (or is in the recent list, which re-opens it).
`at` is required on history endpoints and must be a snapshot this process resolved for that repo (kept per repo,
bounded); any other value is 404, so `at` can never name an arbitrary ref. Paths are query parameters (they
contain `/`).

Errors: `{error: {code, message}}` with 400 (bad input), 404 (unknown repo / snapshot / prompt / rev not in its
history), 409 (repo still cloning), 422 (`not_text` / `too_large`), 500 `git_error` (a local git command failed: the first line of
its stderr, redacted), 502 (clone or fetch failed: a **mapped** message — "repository not found or no access",
"authentication failed", "network unreachable", else "fetch failed" — never git's raw output), 504 (git timed out).
Full stderr goes to the server log only, redacted.

## 13. Security

lite-prompt runs on loopback for one user; the threats are a page on another site, and a crafted request reading or
fetching more than it should.

1. **Loopback only**: the server refuses to bind to a non-loopback address. A Host / Origin guard (adapted from
   lite-eval `server/guard.py`, itself from llm-gateway) rejects non-loopback `Host` and non-loopback `Origin` (DNS
   rebinding, cross-site reads). No CORS headers.
2. **Writes need the page's token**: every `POST` (open and refresh start subprocesses and network traffic; since P9
   also the draft routes and the assistant) requires the viewer's own `Origin` and the per-process token the page was
   served with (`X-Lite-Prompt-Token`, as lite-eval's `X-Lite-Eval-Token`) — or, in the split deployment, the CORS
   origin (§17.6) — and a body of at most 4 KB, except `/draft/*` (512 KB, §21.3) and `/assist` (640 KB, §20.9),
   each on its own route's path only.
3. **Sources are parsed, never passed through**: a GitHub source must match the regex in §6 and lite-prompt builds
   the URL; `GIT_ALLOW_PROTOCOL=https` blocks `ext::`, `file://` and other transports even if a URL slipped through.
   The test suite's local bare repos are reached through `LITE_PROMPT_GITHUB_BASE` (a settings value read from the
   environment at start, never from a request), which also widens the allowed protocols to `file` — only when set.
4. **Allow-list, not path checks**: `path` must be a member of the discovered prompt set at the current ref sha (or a
   historical path of one, as returned by `versions`). `rev` must be `WORKTREE` or a full hex sha that is in that
   prompt's version list (or a merge expansion's list). Anything else is 404 before git runs, so no request can name
   a file outside the set, a ref, or an option.
5. **No shell, no option injection**: argument lists; paths always after `--`; revisions given to git are validated
   shas, never ref names from a request.
6. **Repo config**: `.lite-prompt.toml` is parsed with `tomllib` and validated by pydantic; globs and strings only.
7. Prompt text is rendered by React as text (no `dangerouslySetInnerHTML`); prompts may contain HTML-looking content.
8. **Git output never reaches the page raw**: clone / fetch failures map to fixed messages (§12); other git errors
   show one redacted stderr line (URLs with `user:token@` masked, any `token=` / `password=` / `Authorization` value
   masked). P4 tests a credential helper that prints a fake secret: it appears in neither the API response nor the
   log.
9. **Repository-configured commands**: see §8.6 (fsmonitor off, no textconv / external diff / filters on content).
10. **Served mode** (§17.3): Host / Origin must be the configured public origin, every request must carry the
    proxy's shared header secret, and the password is enforced by Caddy on every path.
11. **Cache paths**: a GitHub source's cache directory is built from the parsed owner and repo, resolved, and must
    stay under the cache root; `.` / `..` names are refused before any path is built (§6).

## 14. Layout, stack and look

```
lite-prompt/
  AGENTS.md  CLAUDE.md  README.md  LICENSE  .gitignore  .github/workflows/ci.yml
  docs/lite-prompt-design.md
  deploy/                      # P5: Dockerfile, compose.yaml (lite-prompt + Caddy), Caddyfile, .env.example,
                               # lite-prompt.toml.example, README (Oracle VM steps)
  backend/
    pyproject.toml             # uv; package lite_prompt; CLI liteprompt; deps: fastapi, starlette, uvicorn,
                               # pydantic, pydantic-settings, typer, jinja2, tiktoken
    src/lite_prompt/
      config.py                # Settings (LITE_PROMPT_), RepoConfig (.lite-prompt.toml at the ref)
      git.py                   # the only module that runs git: run(), CatFile batch, timeouts, env
      sources.py               # parse a source, open / clone / fetch, cache dirs, recent list, per-repo lock
      discovery.py             # rules → prompt set at a sha (§7)
      history.py               # main-line index, versions, marks, worktree, merge expansion, caches (§8)
      diff.py                  # §9, pure
      template.py              # §10, pure
      tokens.py                # Counter protocol, TiktokenCounter, FakeCounter (§11)
      contracts.py             # pydantic response models
      errors.py
      server/  app.py guard.py run.py static/ (frontend build, gitignored, shipped in the wheel)
      cli.py                   # `liteprompt view [SOURCE]`, `liteprompt list SOURCE`
    scripts/dump_openapi.py  scripts/build_frontend.py  openapi.json
    tests/  repo_builder.py  unit/  integration/  e2e/fixture_server.py
  frontend/
    package.json               # same stack and versions as lite-eval's Viewer
    src/client/ (generated)  src/routes/  src/components/  src/lib/  src/styles.css
    e2e/                       # Playwright on 8782 against backend tests/e2e/fixture_server.py
```

`liteprompt view` serves the built SPA, so using it needs no Node; `pnpm dev` proxies `/api` to 8780.

**Look — A · Console** (owner's pick, 2026-12-07): the lite-eval Viewer's tokens (cool-grey canvas `#eef1f4`,
surface `#fbfcfd`, ink `#111827`, rules `#e3e7ec`; light only — the owner dropped the dark palette on 2026-12-07), Inter 13 px for UI,
JetBrains Mono 12 px for prompt text, shas and numbers. Three panes: prompts (220 px) · versions (270 px) · content
or diff (rest). Diff colours follow lite-eval's worse / better pair so they survive colour blindness: **deletions
orange** (line wash `#fbeee5`, word `#f6d2b8`), **insertions blue** (line wash `#e8f0fb`, word `#c9dcf7`); the left
and right picks in the version list are tagged `L` (orange) and `R` (blue). The working-copy row and badge use
lite-eval's warn amber. J / K move between versions. Mockup: artifact "lite-prompt — style options", board A.

Pages:

```
Home        [ open: path or owner/repo ………………… ] [Open]   recent: lite-rag (github) 2h · lite-mem (local) 1d …
Repo        header: lite-prompt · lite-rag · main · a1b2c3d · [refresh] · search
            prompts pane │ versions pane (L / R picks, marks, WT row) │ content of one version, or the diff of L → R
Compare     summary line (+1 line · 4 changed · +14 −4 words · vars + hits[].title · ≈ 412 → 443 tokens)
            side by side ⇄ unified · whitespace dimmed · full file toggle
```

## 15. Stages and acceptance

Each stage is a vertical slice that ends usable, and ends with the close-out (AGENTS.md Workflow): all checks
green, every new test seen red once, `/simplify`, Codex review, fixes or written rejections, re-run, owner
go-ahead, commit. Split after the 2026-12-07 Codex review of the whole plan: history and marks are separate stages,
and remote sources are separate from the working copy.

| Stage | Scope | Acceptance |
| --- | --- | --- |
| **P0 Skeleton** | backend package + `liteprompt view` serving the SPA; guard + token; `GET /api/repos/{id}` for a local path given on the CLI; openapi dump + check; frontend scaffold (A · Console tokens) with generated client; Playwright wiring; LICENSE; CI; ports and project KB registered; then, as a separate gate, the public GitHub repo `ArthurGao/lite-prompt` | ruff, mypy strict, pytest; `pnpm typecheck lint test build e2e`; guard tests (non-loopback bind refused before binding, foreign Host / Origin 403, POST without token 403, chunked / understated bodies over 4 KB 413); `http://127.0.0.1:8780` shows the repo name, branch and sha; CI green after publishing. Plan: `docs/superpowers/plans/2026-12-07-p0-skeleton.md` |
| **P1 Prompts and versions (local)** | discovery (§7) incl. `.lite-prompt.toml`; main-line index and content (§8.1, §8.2); snapshots (`at`); repo page: prompt list, version list, content view (not-text / too-large versions shown as such) | discovery glob / extension / mode table tests; integration on a scripted repo: create → edit ×3 → rename with edit → mode-only commit (not a version) → feature branch with 3 commits merged with `--no-ff` (one version, the merge) → `merge -s ours` of a branch that changed it (no version) → evil merge (a version) → delete + re-add (history starts at re-add); snapshot tests (a commit between two requests: the old `at` still answers, an unknown `at` 404); allow-list tests (path outside set, ref name, option-looking path, `at` not resolved by this process → 404, no git call); read-only test (`.git/` byte- and mtime-identical after a full API walk, and an fsmonitor hook fixture never runs); e2e: open → prompt → old version |
| **P2 Marks and working copy** | release marks (§8.3); working copy (§8.4); "ref moved — refresh" notice | marks: annotated and lightweight tags on the main line, a tag cut on a branch that changed the prompt ("tag differs"), a tag before the prompt existed (no mark), a tag not reachable (ignored); timing: a synthetic repo with 5 000 main-line commits, 300 tags (50 off the main line) and 60 prompts computes all marks in under 3 s on the dev machine; worktree: modified, deleted, CRLF repo with `autocrlf` and a clean `git status` → not modified, ref ≠ HEAD → no WT row; e2e: tag chip on the right version, WT row on a modified prompt |
| **P3 Diff** | §9, §10, §11; compare page (any two versions, two different prompts, WT vs HEAD), side by side / unified | hand-written diff cases: one Latin word, one Chinese character in a sentence, whitespace-only line, moved paragraph, CRLF vs LF, empty side, unequal replace (no inline spans); bounds: two repetitive near-1 MB inputs (10 000 identical lines with scattered edits) diff in under 2 s with `coarse: true`; template cases on lite-rag-shaped templates (custom filters parse), added / removed variable, new attribute on a loop variable, include added, dynamic include, `{% trans %}` parse error; token delta with the fake counter; e2e: pick v2 and v5 → highlights and variable chips |
| **P4 GitHub sources** | §6 GitHub path (partial clone, refresh, per-repo lock, progress, token from the environment through a credential helper), the deploy config's repo list usable in local mode (`liteprompt view --config lite-prompt.toml`) | source parser table (accepted / rejected, incl. `owner/..`, `owner/.`, `ext::…`, `-u…`, `../x`, `owner/repo.git`, full URL, mixed case → one canonical id); cache path stays under the root; clone and fetch against a local bare repo via `LITE_PROMPT_GITHUB_BASE`; discovery on a blobless clone with `GIT_NO_LAZY_FETCH=1` (no blob fetched at list time); concurrent open → one clone; a credential helper printing a fake secret → secret in neither the 502 body nor the log; the token never in a URL, `.git/config` or argv (`ps`); repo_id collision refused; e2e: open a configured fixture "GitHub" repo → prompt |
| **P5 Served mode and deployment** | §17: served mode (bind, guard, proxy secret, configured repos only, timed refresh), Dockerfile, compose with Caddy, deploy README; deploying to the Oracle VM is a separate, owner-approved step | guard tests for served mode (wrong Host / Origin / missing proxy secret → 403; local paths and `POST /api/repos` refused); a served app refuses to start without `public_origin` and a proxy secret; `docker compose up` on the dev machine: through Caddy without the password → 401, with it → the configured repo's prompts; the app container's port is not published; image builds for linux/arm64 (buildx) and stays under 300 MB; no token in `docker history`, image layers or logs |
| **P6 Home, polish and release** | home page with open box and recent list (local mode, G12); merge expansion (G13); prompt search / filter; J / K; README; wheel with the built SPA; whole-repo close-out | merge expansion tests; wheel installs into a clean venv and `liteprompt view --check` serves the SPA with no Node; e2e on the wheel's server |

Stage record: appended here after each close-out (date, commits, Codex findings fixed / rejected with reason).

#### P0 Skeleton — 2026-12-07

Done: `lite_prompt` package (git runner, local sources, errors with status / code, redaction), FastAPI app behind
the loopback guard, `liteprompt view [SOURCE] [--check]`, OpenAPI contract with a staleness test, A · Console SPA
(home lists open repos), Playwright e2e on a scripted repo, CI (backend + frontend jobs). Checks: backend ruff,
format, mypy strict, pytest 66 passed; frontend typecheck, lint, vitest 7 passed, Playwright 1 passed;
`liteprompt view ../lite-rag --check` → `/` 200, `/api/health` 200. Plan: `docs/superpowers/plans/2026-12-07-p0-skeleton.md`.

Changes from the plan (each a ledgered ruling): work on branch `p0-skeleton`; `Git.try_run` replaced by named
lookups (`resolve_commit`, `current_branch`, `has_branch`) where exit 1 alone means "absent" — a broken git had
read as "has no commits"; opening a directory git refuses is a 400 with git's first line (no stderr matching, any
locale); bind-refusal tests go through `view --check` / `_viewer` after a mutation made the planned `serve()` test
really listen on 0.0.0.0 (stopped at once); the e2e asserts an inline favicon (headless Chromium never requests
`/favicon.ico`); `RepoDetail.path` dropped (equal to `source`).

/simplify (reuse, simplification, efficiency, altitude): applied — shared test fakes and fixtures, one
`base_url`, one error handler over `status` / `code` / `public()` with the guard serialising `ErrorBody`, 3 → 2
git calls per repo request, unused code and four unused frontend dependencies removed, version read from package
metadata. Deferred: a recent list that needs no git calls and the per-repo snapshot store (P1 / P4 design work),
bulk history in `RepoBuilder` (P1 / P2), `RequestValidationError` → 400 envelope (P1, first route with query
parameters).

Codex review: 3 findings, all fixed red → green — repo-selecting git variables (`GIT_DIR`, `GIT_CONFIG_COUNT`, …,
the list `git rev-parse --local-env-vars` prints) are dropped from the launching environment; a hung
`git --version` is exit 2, not a traceback; the page shows the API's error message instead of an empty one.
None rejected.

#### P1–P5 — 2026-12-07, built in four parallel tracks and integrated

How: contracts first (`e3fc57a`: every P1–P3 route and model, RepoBuilder history operations), then four subagents
in their own git worktrees — A (P1 + P2 history), B (P3 diff / template / tokens, pure), C (P4 + P5 GitHub, served,
deploy), D (frontend) — each test-first with mutation checks and its own Codex review; then integration on branch
`integrate` (A → C → B → D) by the main session.

Checks at the end: backend ruff, format, mypy strict, pytest **358 passed**, openapi current; frontend typecheck,
lint, vitest **65 passed**, Playwright **3 passed** (home; P1 open → prompt → old version; P3 pick v1 and v3 →
word highlights, variable chip, unified view); `liteprompt view ../lite-rag --check` and
`liteprompt view ArthurGao/lite-rag --check` (a real clone, manual) → `/` 200, `/api/health` 200; Docker image
builds on arm64, 262 MB (sum of layers), tiktoken counts offline on a read-only root. CI green on `main` after
publishing (P0).

Changes from the design, each recorded where it applies: marks via `for-each-ref --merged` + one `rev-list` walk
(§8.3; the binary search measured 11.6 s); diff work budget and the wider meaning of `coarse` (§9); no token
estimate in version lists (§11); synchronous clone, tag refs, per-service env, perl purge, tiktoken prefetch
(§17.5); `RequestValidationError` → 400 envelope and 4XX / 5XX declared as `ErrorBody` (§12); command-line
discovery overrides (§7).

Integration findings: (1) `read_blob` ran without the cache clone's environment, so lazy blob fetches in a GitHub
clone were refused — a merge-semantic bug between A (new Popen path) and C (`Git.env`), caught by the new
cross-track test and fixed red → green; `_run` and `read_blob` now share `_argv` / `_env`. (2) The frontend's Refresh
could not call `POST /refresh` (the route did not exist when D built it): it now posts with the page's token.

/simplify on A, B, D and the integration (C had its own): applied — one validation-error formatter (was four), shared
git argv / env, `context` validated at the route, one `TooLarge` path, per-repo single-flight index builds (a cold
build of one repo blocked every other repo's requests: test red at 10 s → green), the index cache key includes a
tag fingerprint (a tag created or fetched on an unchanged sha never reached the marks: test red → green), lists that
carry working-copy state re-read after 5 s in the browser, shared test API / fake-git helpers, `WORKTREE` / `LineNo` /
`Notice` reuse. The allow-list test's "no git call" became "no call but the fixed tag-fingerprint command": the
spec (§13.4) is that no request input reaches git, and that command takes none. Deferred: the index walks the whole
main line (0.29 s at 5 000 commits); per-blob caching of token counts and template analysis; a separate working-copy
endpoint; `GET /api/repos` failing as a whole when one repo errors and its git calls per repo (P6, with the recent
list's contract); a version row's subject line is not part of its link.

Codex review of the integration: 2 findings, both rejected — "the token stops working for lazy fetches after a
restart": every git call in a cache clone gets the credential helper from the current process's environment, so a
restart with the token works and one without it cannot read a private repo by design (§17.3); "a dangling cache
path is taken for a clone": clones land in `.<name>.partial` and are renamed only when complete.

Open for the owner: the domain for the served deployment, which VM, whether private repos are listed (token), amd64
build not yet verified.

#### P5b — 2026-12-07, split deployment, then a public demo

Built: backend `cors_origin` (the guard answers preflights and adds the CORS headers for that origin only; its
writes need no page token), the Vercel sign-in gate (Routing Middleware, HMAC session cookie, `/api/auth/*`
functions, credential as `Authorization: Basic`; a subagent in its own worktree, 20 mutations caught, its own Codex
review: one finding fixed, one partly rejected with the reason), the standalone Caddyfile's CORS gate, then — owner
decision, the page is shown to interviewers and costs nothing — an explicit public switch: `VITE_PUBLIC_ACCESS=true`
and `deploy/Caddyfile.public`. A first plan shared cairn's Caddy through an imported site file (built, rehearsed
with cairn's own `rehearse.sh public`: smoke and 4 e2e green, Codex-reviewed); dropped when the owner chose to stop
cairn's demo, which had in fact been stopped for three weeks; cairn's repository was left unchanged.

Deployed: the API on `cairn-demo` (lite-prompt's own Caddy, Let's Encrypt for `lite-prompt.<ip>.sslip.io`, four
public repos: lite-rag, lite-mem, lite-eval, llm-steward); the page at `https://lite-prompt.vercel.app` (project
`lite-prompt`, Root Directory `frontend`, git deploys from `main`). Checked from outside: the API's preflight for the
page origin 204, another origin 403, the app port unreachable; in a browser on the Vercel URL, with no sign-in: the
repo list, lite-rag's prompts and versions with a real o200k estimate, a compare with word highlights, a variable
chip and the token delta. Checks: backend 366 passed, frontend 142 passed, e2e 3 passed, CI green on `main`.

Found on the way: the config file must be readable by the container's user (uid 10001), so `lite-prompt.toml` is
644 (it holds no secret) and only `.env` is 600; the bcrypt hash in `.env` must stay single-quoted (Compose
interpolates `$`); the default Caddyfile without credentials answers 401 to everyone (closed, checked). Vercel: the
MCP tools could not create the project or its env (403), the CLI could; a new project starts with Vercel
Authentication on preview URLs only and git deployments disabled (enabled).

#### P7a — 2026-12-07, prompts in code: built in three parallel tracks and integrated

Built (design §18.1, §18.2, §18.4, §18.5; as built: §18.7): the contracts first (ids, the code fields, `Candidate` /
`Scored`), then three subagents in their own worktrees — the tree-sitter scanner (C#, Python, TS / JS; about 60
mutations caught, 6 000 fuzzed inputs, two Codex rounds: one finding fixed — a `StringBuilder` reused after `Clear()`
or `= new` — two rejected: a bare string statement is no candidate, both branches of an `if` stay one template); the
score, `[code]` config, ids, history and API against a fake scanner (28 mutations, 27 caught, the other changes no
output; Codex: three findings rejected — the oldest commit of an unchanged text is kept on purpose, the tag
fingerprint call before a refusal is fixed and carries nothing from the request, two concurrent builds scanning one
blob twice only costs work); the page (grouping by file, code rows, "Show uncertain", code context; one bug found on
the way: the compare link sent the file instead of the id). Integrated: the real scanner replaced the fake; the score
was calibrated on the demo repo (§18.7) and `Version` / `Content` gained `id` (their `path` had held the id, so the
page showed `file#Symbol:42`).

Close-out: `/simplify` (four reviewers) — fixed: the scan cache threaded through a ContextVar (now a parameter), a
stand-in scanner left in `conftest.py`, an `importlib` loader, three placeholder grammars that disagreed (one now, test
red first), a NUL probe and a size message written three times, the prompt / code file selection written twice, a
second `_shape` pass per candidate, marks reading the same (commit, path) once per prompt and one text comparison
per tag (one batch now), a quadratic filter in the prompts pane; the scan cache is bounded by the text it holds (a
test found its hits were not refreshing recency, fixed red → green); and **a blobless cache clone fetched each source
blob on its own** — now one batch (test: six files, one new promisor pack, red first; lite-rag's first listing 31 s →
1.5 s). Skipped, with the reason: one shared parent-walk for the three languages' scanners (mutation-tested
per-language behaviour, the grammars differ; not worth the risk now); one "text at a blob" abstraction over file and
code prompts in `history.py` (a larger restructuring; the code-prompt branches are few and tested); caching scores
(they are recomputed only for a new snapshot or tag); reading a working-copy file twice for its content (local mode,
one file); the scanner keeping its own 1 MB guard (it is pure and must not import `history`); a shared Popen helper
in `git.py` (the three calls differ in stdin, stderr and process group); one label helper for the pane row and the
compare option (different formats). Codex on the whole stage diff: one finding, fixed — when a symbol's first string
was removed, the one left took over the removed one's history (test red first; the left string is now followed by its
text).

Checks: backend ruff, format, mypy (strict) clean, 596 passed, openapi current; frontend typecheck, lint, 160
passed, build; e2e 4 passed (new: a C# prompt listed under its file at its line, opened, its code shown, v1 → v2
diffed; seen red by sending the file instead of the id).

After the commit, a security review of it found two ways a hostile repository could stall a scan (§13.9), both fixed
red → green and mutation-checked: the score's tag-pair regex backtracked quadratically on many unclosed `<a>` (a
600 KB candidate took 500 s; now one linear pass); a join with a long separator between many parts built text many
times the file's size and was rebuilt once per literal (now capped at the 1 MB source limit and built once per scan).

#### P7b / P7c — 2026-12-07, model review and the demo with prompts in code

P7b built by a subagent in its own worktree (§18.3 as built): `review.py`, lite-model 0.8.0 (release wheel; its pins
moved pydantic to 2.14.3 and typer to 0.27.3), `[review]` in the deploy config, tests on lite-model's `FakeModel` only
(29 mutations caught; its own /simplify and Codex review — fixed: a budget not shared by two processes over one cache;
rejected: "the first visitor request triggers calls", as the decision then stood). The Codex review of the whole
stage diff raised that same point as High, and on reflection it holds: in served mode the first request to a snapshot
started the reviews. Fixed (tests red first, mutation-checked): served mode only prepares review items when it builds
an index; the timed refresh thread submits them, at start and after each fetch (`run.review_pass`); local mode, the
owner's own viewer, still submits when it builds. A review now starts at most `refresh_minutes` after a push.

Deployment changed on the way (owner decision): instead of a bridge unit and a firewall rule, `compose.gateway.yaml`
puts both services on the host network, as cairn's worker is, and the Caddyfiles take `{$UPSTREAM}` (checked with
`caddy adapt` with and without it, and `docker compose config` on the overlay). Codex on the overlay: the app binds
loopback, Caddy is still the only way in, the guard and the token hold.

P7c: `ppmai-prompts-sim` regenerated (force-pushed with its tags): a C# service with a raw-string fallback prompt
(three versions), a verbatim string passed to `ChatMessage.CreateSystemMessage`, a Word add-in template literal, a
`StringBuilder` user prompt removed when prompts moved to files, and non-prompts (SQL, an HTML e-mail, log
messages) that are not listed; `[code] include = ["src/**"]` keeps its own generator script out.

Checks: backend ruff, format, mypy clean, 649 passed, openapi current; frontend typecheck, lint, 163 passed, build.

#### P8 — 2026-12-07, visitors open any public GitHub repo

Contracts first (`/api/info`, `POST /api/repos`, `pinned`, the P8 errors, `[open]`), then two subagents in their own
worktrees: the backend (visitors, anonymous clones, limits, eviction, `visitors.json`, scan cap, no review / refresh
for visitor repos; 34 mutations caught; its Codex review: fixed — the size checked only after cloning, unbounded
waiters, NaN timestamps) and the home page (open box, pending and error states, pinned and "Recently opened" lists,
e2e opening a second fixture repo; 13 mutations caught; Codex: nothing). Codex on the merged stage diff: three
findings, all fixed red → green and mutation-checked — `ls-tree` output held whole before the 5 000-file cap (now
read up to 64 MB), a stale visitor clone's fetch not size-capped (now watched; over the limit the repo is removed),
the rate limiter's address table unbounded (now capped). Accepted, with the owner's moderate limits: scan bytes
bounded by file count, not bytes (§19.5). Found on the way: the subagent's control experiment showed macOS's system
git config answering github.com with the keychain credential unless `GIT_CONFIG_NOSYSTEM=1` — visitor clones set it.

Checks: backend ruff, format, mypy clean, 690 passed, openapi current; frontend typecheck, lint, 191 passed, build;
e2e 5 passed.

After the commit, a security review of it: fixed (red → green, mutation-checked) — a visitor open of a repo whose
anonymous fetch is refused (deleted, made private, or a clone left from a credentialed run) showed the cached clone;
now 404 and the clone removed; the page's refresh of a visitor repo was not size-capped; now it is, and over the
limit (or refused) the repo is removed. Acknowledged, not changed: on-demand blob reads are bounded by count (§19.5).

Follow-ups the same day (tests red first, mutation-checked): a clone on disk that is not a registered visitor repo is
fetched anonymously however fresh, before a visitor sees it (security review); `raise SystemExit("…")` on
anthropic-quickstarts scored 0.75 — "system" anywhere in a callee's name counted as a system-message sink, now only
`…System(Chat)Message…` does, and `…Exit` joins `…Exception` / `…Error` as an exception message; the default
discovery rules find .NET prompt files (`Prompts/`, `*.prompty`, `skprompt.txt`, §7). `.resx` stays out by default
(mostly UI strings; a repo can include it).



- **2026-12-07, builder check (subagent) of the first draft**: `--follow` misbehaves on merges; Jinja's
  `find_undeclared_variables` fails on lite-rag's custom filters; default glob caught `__init__.py`; tag lookup
  without rename handling; `hash-object` vs autocrlf. All fixed in §7, §8, §10.
- **2026-12-07, Codex review of the P0 plan**: 7 findings (direct bind-refusal test, streamed-body 413 test, commit
  identity via env, `GitError` → JSON 500, e2e `webServer` spelled out, GitHub publishing as its own gate, port-test
  wording). All accepted into the P0 plan.
- **2026-12-07, Codex review of the whole plan**: 9 findings, all accepted — hostile-repo policy (§8.6, §13.9),
  `owner/..` cache escape (§6, §13.10), snapshots via `at` (§5, §12), no blob reads at list time (§7), marks per tag
  with a timing bound (§8.3, P2), line-diff bound (§9, P3), mapped clone / fetch errors and redacted stderr (§12,
  §13.8), P1 and P3 split into P1–P4 (P5 / P6 added later the same day for deployment), 16-hex `repo_id` with collision refusal (§5). Codex could not run git in its
  read-only sandbox; the main-line log claims were verified separately on git 2.55 (§8.1). Found while applying
  them: `ls-tree --long` reads blobs on a partial clone, so listing uses plain `ls-tree` (§7).

#### P9a — 2026-12-07, drafts kept in the browser (§21)

Built task by task from `docs/superpowers/plans/2026-12-07-p9-drafts-and-assistant.md`, each task implemented by a
subagent and reviewed by a fresh one (spec + quality) before the next. Backend: `drafts.py` (path labels, `git apply`
patches with CRLF and no-final-newline handling), `POST /draft/{diff,analyze,patch}` sharing the compare builder with
`GET /diff`, label and size rules on the request models, 512 KB bodies on the draft routes only (the app hands the
guard the predicate), a served-mode limit of 60 draft requests per address per minute. Frontend: `lib/drafts.ts`
(localStorage, `useDrafts` live across tabs, CRLF kept by `withBaseNewlines`), the in-app `ConfirmDialog`, the editor
route (autosave, flush on leave, base-gone fallback to the newest version, server-side token and variable footer),
**Edit**, **New draft**, the Draft row and compare with `rev=DRAFT`. Review findings fixed red → green: patch headers
injectable through control characters or `"` in a label; storage keys ambiguous for a file named `new:…` or a source /
ref with `@` or `:` (now encoded, with a kind segment — §21.2); a background refetch unmounting a fresh draft's editor;
a failed versions read swallowed (Download disabled with no reason); the editor computing a variable set difference
(now the server's `VariableDiff`). Close-out: /simplify (4 angles, 46 findings: 24 applied — one line splitter, one
base-wording function, reactive draft list, text digests in query keys with aborted superseded requests, an autosave
hook, the rate limit as a route dependency; skipped with reasons: newline normalisation on the server, a side-union
model for compare, dropping the server's Content-Disposition, publishing rules in `/api/info`); Codex on the slice:
no findings. Checks: backend 796 passed, ruff, mypy, OpenAPI check; frontend typecheck, lint, 308 unit tests, build,
9 e2e (incl. Edit → Compare → Download patch and the real-browser dialog). Open for the final review, closed there:
Edit shown on a deleted working-copy row — fixed (M2); text over the cap dropped on leave — accepted (the stored
draft is intact and the editor says "Not saved" until the text fits).

#### P9b — 2026-12-07, the prompt assistant on versions (§20)

Built task by task (config and codes, messages and `Assistant`, routes and CLI, the panel), each reviewed before the
next. `[assist]` reads `name:code` pairs from `LITE_PROMPT_ASSIST_CODES` (`codes_env` must be `LITE_PROMPT_…`); the
route admits the code once, then the allow-list, then the answer store (content-addressed, before any diff is built),
then the per-address limit, the code's and the global daily budgets, at most two calls in flight, the model call
through lite-model role `prompt.assist`. Review findings fixed red → green: budgets refunded for billed model failures
(a crafted prompt could bypass the daily budgets — now only unbilled failures refund); a refund after 00:00 UTC given
to the new day; the served per-address keying untested; access codes and model keys inherited by every git
subprocess and by `git --version` (now every `LITE_PROMPT_*` and every key variable the model configs name is
dropped); Forget code leaving a typed code in the field; two submits in one task sending two requests; a follow-up
running on another task's answer (Codex). After 10 wrong codes an address is refused for the hour even with a right
code (no oracle). Close-out: /simplify (4 angles, 46 findings: one code admission per request, cache before diff, one
model-client builder, one digest, a `_Charge` for budgets, shared tones and quote lookup; skipped with reasons:
a second JSON store merged with the review's, generalising RateLimiter / DailyBudget); Codex: three findings — one
fixed, two rejected (limits in process memory: `serve` is one process, recorded in §20.9; answers shared across repos
with identical inputs: content-addressed by design). Checks: backend 953 passed, ruff, mypy, OpenAPI check; frontend
typecheck, lint, 327 unit tests, build, 10 e2e (Review this change → follow-up).

#### P9c — 2026-12-08, the assistant on drafts, and the P9 final review

Built in two tasks, each reviewed before the next. Backend: a side of `/assist` may be a draft `{path, text}` (at most
one; the known side still goes through the allow-list), a draft's answer is never stored (its `answer_id` hashes the
whole data block), a draft's follow-up resends the draft and its `first_answer` — inside the data block, as untrusted
data — bounded by size (34 148 characters, derived from the answer's own bounds), depth and control characters;
`/assist` takes 640 KB bodies so the character caps speak first for text without control characters. Frontend: the panel beside the draft editor
(Suggest improvements, and Review this change from the base) and beside a draft side on the compare page; **Use as
draft** on a rewrite (the right side's draft, the in-app dialog when the draft has edits; on the editor, in place).
Review findings fixed red → green: a deeply nested `first_answer` crashing the size walk before the code check (now
an iterative walk with a depth bound); the code context of a version pair taken from the wrong side.

Final whole-branch review (P9a–P9c): one Critical — `compose.yaml` never passed `LITE_PROMPT_ASSIST_CODES` to the
app, so `[assist]` on the VM would have stopped the demo (fixed, with a test that every variable the example config
names reaches the app); Important: the deploy README's `[assist]` steps, this stage record and the Caddy comment
(written), the Use as draft notices untested (tested). Minor, fixed red → green: a model answer with a control
character the server would then refuse as a `first_answer` (now spaces, §20.5); Edit on a deleted working-copy row;
a prompt file with `#` in its path analysed as a prompt in code (§21.3); the editor offering Suggest improvements
before its base text was read (§21.6); an unreachable "too large" notice removed. Design corrections D1–D11
(§13.2, §17.4–§17.5, §20.3–§20.9, §21.3, §21.6). Deferred with reasons in the review: the data block built before
the per-address limit and budgets (code holders only; the diff has its work budget), prompt paths with `"`, `\` or
more than 255 characters cannot be drafted (§21.3), and 17 minor items (no in-flight dedupe of identical misses,
answers reachable by id after a repo leaves the config, a kept code meeting the wrong-codes lockout, quotes in
collapsed regions, panel a11y polish and file size, improve on a code-prompt draft without code, two-tab races of
one draft). Simplify on P9c, applied where behaviour-neutral: one walk measures a first answer's size and control
characters, one `helper.ask` in the route, `baseOf` for a draft's base, the compare page's Use as draft target
named, `rewriteToDraft` resolving its target once. Codex on P9c: DEL and the C1 controls passed the `first_answer`
check and the model-output cleanup — both now refuse / replace them (fixed red → green); a draft dense in control
characters can meet the body cap (413) before `draft_too_large` — documented in §21.3 / §21.6, not changed. Checks
after the fix wave: backend 989 passed, ruff, mypy, OpenAPI check; frontend typecheck, lint, 353 unit tests, build,
11 e2e.

## 16. Calls made by the designer (owner may override)

- git CLI on a clone, for both entry kinds (§4); GitHub sources as partial clones in `~/.cache/lite-prompt/`.
- Version mechanics: first-parent with merges diffed against their first parent; mode-only and type changes are not
  versions; a delete + re-add starts a new history (§8.1).
- Marks via ancestry on the main line, with "tag differs" when a branch tag changed the prompt (§8.3).
- `WORKTREE` pseudo-version (G11) and cross-file compare (G8) as cheap extensions of the owner's ask.
- tiktoken `o200k_base` as the token estimate (§11).
- Default discovery: `**/prompts/**` with a text-extension allow-list; tag pattern `v*`.
- Snapshots: history requests name the sha they read (`at`); the page moves only on refresh (§5, §12).
- `repo_id` = 16 hex of sha256 of the canonical source; GitHub sources lower-cased (§5, §6).
- CLI `liteprompt`, env prefix `LITE_PROMPT_`, ports 8780 / 8781 / 8782, Apache-2.0.
- Not a library: nothing imports lite-prompt. Released as a GitHub Release wheel only if the owner wants it installed
  outside the repo.

## 17. Served mode and deployment (G14, G15)

Owner decision 2026-12-07: lite-prompt must deploy on its own (for example on the Oracle Cloud VM), used by a few
people behind Caddy with one shared password, showing only the repos its config lists.

### 17.1 Two modes

| | Local mode (default) | Served mode |
| --- | --- | --- |
| Started by | `liteprompt view [SOURCE]` | `liteprompt serve --config /etc/lite-prompt/lite-prompt.toml` (the container's command) |
| Listens on | 127.0.0.1 only | the container's interface (`0.0.0.0` inside the container), port **not published**; only Caddy on the compose network reaches it |
| Who may call | the user's own browser (loopback Host / Origin guard, §13) | Caddy: every request carries the proxy secret header; Host / Origin = the configured public origin |
| Authentication | none (loopback) | Caddy `basic_auth` on every path (bcrypt hash in the VM's `.env`), as cairn-demo does |
| Repos | any local path or GitHub source the user opens | exactly the `[[repos]]` the config lists; `POST /api/repos` is 405, local paths are refused |
| Fresh data | on refresh | on refresh, plus a timed `fetch` per repo (`refresh_minutes`, default 10) |

A served app refuses to start unless the config sets `public_origin` and the environment has
`LITE_PROMPT_PROXY_SECRET` (at least 32 characters): there is no served mode without the proxy in front.

### 17.2 Deploy config (`lite-prompt.toml`)

```toml
mode = "served"
public_origin = "https://prompts.example.org"   # what the browser sees; the guard allows exactly this
refresh_minutes = 10

[[repos]]
source = "ArthurGao/lite-rag"                   # parsed as in §6; lowercased canonical id
ref = "main"                                    # optional; default the remote's default branch

[[repos]]
source = "ArthurGao/lite-mem"
```

Secrets are never in this file: `LITE_PROMPT_GITHUB_TOKEN` (a fine-grained, read-only token: Contents read,
Metadata read, only the listed repos; empty for public repos) and `LITE_PROMPT_PROXY_SECRET` come from the
environment (the VM's gitignored `.env`). The same file works in local mode (`liteprompt view --config …`) to open a
fixed set of repos.

### 17.3 Security in served mode

- **Proxy secret**: Caddy adds `X-Lite-Prompt-Proxy: <secret>` (`header_up`) to every upstream request; the guard
  compares it in constant time and answers 403 otherwise. If the app's port were ever published by mistake, it still
  answers nothing useful without Caddy.
- **Host / Origin**: the guard's loopback rule becomes "equal to `public_origin`'s host" (plus loopback for the
  container's own health check, which bypasses Caddy and carries no Origin). No CORS headers.
- **Writes**: only `POST /api/repos/{id}/refresh` exists in served mode; it needs the page's Origin and token (§13.2),
  and is rate-limited to one fetch per repo per minute.
- **GitHub token**: given to git only through a credential helper that reads `LITE_PROMPT_GITHUB_TOKEN` from the
  environment of that one git call; never in a URL, `.git/config`, argv, the image or a log; clone / fetch errors
  are mapped messages (§12). The cache clones live on a named volume (`/data`), not in the image.
- **Container**: non-root user, read-only root filesystem except `/data` and `/tmp`, no Docker socket, health check
  `GET /api/health` on loopback.
- **Caddy**: automatic HTTPS for the configured domain (or Caddy's internal CA when there is no domain, as a
  fallback for a first test), `basic_auth` on `/*`; the bcrypt hash lives in `.env`, never in the repo.

### 17.4 Deployment kit (`deploy/`)

- `Dockerfile`: stage 1 `node:22` builds the SPA; stage 2 `python:3.12-slim` + `git` + the `lite_prompt` wheel with
  the SPA inside; `USER` non-root; `HEALTHCHECK`; builds for `linux/arm64` and `linux/amd64`.
- `compose.yaml`: `lite-prompt` (no `ports:`; `expose` only; `/data` volume; `env_file: .env`; config mounted
  read-only) and `caddy` (ports 80 / 443, `Caddyfile`, its own data volume).
- `Caddyfile`, `.env.example` (`LITE_PROMPT_PROXY_SECRET=`, `LITE_PROMPT_GITHUB_TOKEN=`, `BASIC_AUTH_USER=`,
  `BASIC_AUTH_HASH=`, `DOMAIN=`; since P9 `LITE_PROMPT_ASSIST_CODES=`), `lite-prompt.toml.example`.
- `README.md`: build on the VM (`docker compose build` — arm64 native), create the token and the password hash
  (`caddy hash-password`), open 80 / 443 in the VM's security list, start, verify (401 without the password, 200 with
  it), update (`git pull && docker compose up -d --build`), roll back, and switch off. Oracle specifics follow
  `KB/global/accounts/oracle-vm/README.md` (Always Free limits, SSH only from the owner's IP). Since P9 also the
  `[assist]` steps: create the access codes, put them in `.env`, uncomment `[assist]`, restart, check `/api/info`,
  hand a code out, revoke one.

### 17.5 As built in P5 (2026-12-07)

- A configured repo is cloned **synchronously** at start (and on open): the API has no `cloning` state or 409 yet;
  a slow first clone delays start-up, not a page.
- A configured `ref` may be a branch of the remote or a tag (branch first).
- No git call inherits `LITE_PROMPT_GITHUB_TOKEN` or `LITE_PROMPT_PROXY_SECRET`: the token reaches only the
  credential helper of a cache clone's own calls, so a local repo's filter programs cannot read it.
- `compose.yaml` gives each service only its own variables (`environment:`), not a shared `env_file`, so Caddy never
  sees the GitHub token. The app's are `LITE_PROMPT_PROXY_SECRET`, `LITE_PROMPT_GITHUB_TOKEN` and, since P9,
  `LITE_PROMPT_ASSIST_CODES` (empty without `[assist]`); the gateway overlay adds `LITE_PROMPT_GATEWAY_TOKEN`. The
  P9 final review found the codes missing (a config with `[assist]` would have refused to start in the container,
  and Caddy, waiting on a healthy app, with it); a test now checks that every variable the example config's
  `[review]` / `[assist]` read reaches the app's environment. `compose.rehearsal.yaml` publishes Caddy on 127.0.0.1:8783 / 8784 for a local rehearsal.
- The image purges perl (git's porcelain only) to stay under 300 MB (245 MB measured on arm64) and carries the
  tiktoken encoding (§11).
- Verified on the dev machine (Docker, arm64): 401 without the password, 200 with it, refresh needs the page's token
  and Origin, `POST /api/repos` 405, a request without the proxy secret 403, the app's port unpublished, uid 10001 on
  a read-only root, no secret in `docker history`, `docker inspect` or the logs. The amd64 build is not yet verified.

### 17.6 Split deployment: the page on Vercel, the API on cairn-demo (P5b, owner decision 2026-12-07)

The owner chose cairn's pattern (KB `projects/cairn/integrations/demo-deployment/`): the page runs on Vercel behind a
sign-in page; the browser calls the API on the Oracle VM directly, with the same credential as basic auth; the API
runs on the existing `cairn-demo` VM with **lite-prompt's own Caddy** (`deploy/compose.yaml`) — the owner stopped
cairn's demo there on 2026-12-07, which frees 80 / 443 (a first plan shared cairn's Caddy through an imported site
file; dropped with that decision); the hosts are Vercel's default domain and `<VM IP>.sslip.io` (the IP lives only
in Vercel's and the VM's environment, never in this public repo).

**Backend (served mode, `cors_origin`)**

- `lite-prompt.toml` gains `cors_origin = "https://<project>.vercel.app"` (optional; exact origin, https, no path).
- The guard accepts that Origin besides `public_origin`. For it, the app answers CORS itself: preflights (`OPTIONS`
  with `Access-Control-Request-Method`) get 204 with `Access-Control-Allow-Origin: <cors_origin>`, `Vary: Origin`,
  `Access-Control-Allow-Methods: GET, POST`, `Access-Control-Allow-Headers: Authorization, Content-Type`,
  `Access-Control-Max-Age: 600`; every other response to that Origin carries `Access-Control-Allow-Origin` and
  `Vary: Origin`. Never `*`, never credentials mode (`Allow-Credentials` stays absent: the page sends the
  credential as an explicit `Authorization` header, not cookies).
- A write (`POST /refresh`) from `cors_origin` needs no page token: the page on Vercel has none (the backend did
  not serve it), and a cross-site page cannot make a browser send this origin, nor attach `Authorization` without a
  preflight the app only grants to `cors_origin`. Writes from any other origin keep the token rule (§13.2).
- The proxy secret and Host rules are unchanged; preflights pass through Caddy without the password (as cairn's).

**Caddy (`deploy/Caddyfile`)**

`CORS_ORIGIN` (from `.env`, default `https://cors.invalid`): `basic_auth` on everything except preflights from that
origin, and the 401s Caddy writes name it so the page can read them (as cairn's Caddyfile does); the proxy secret
and `reverse_proxy lite-prompt:8780` are unchanged.

**Frontend on Vercel**

- Project `lite-prompt`, Root Directory `frontend`, deploys from git. Env: `VITE_API_BASE` (the API's https origin,
  build time), `DEMO_USER`, `DEMO_PASSWORD`, `SESSION_SECRET` (server only). A missing one closes the site.
- Routing Middleware (`frontend/middleware.ts`) lets only `/login`, `/api/auth/*` and static assets through
  without a valid session cookie (HMAC-signed with `SESSION_SECRET`, HttpOnly, Secure, SameSite=Lax, 12 h); others
  redirect to `/login?next=<path>` (a `next` that is not a same-site path is ignored).
- `POST /api/auth/login` (a Vercel function under `frontend/api/`; the viewer's own API lives on the VM, so
  the Vercel project's `/api` is free) compares user and password in constant time, sets the cookie; the page
  keeps the credential in `sessionStorage` and sends it as `Authorization: Basic` on every API call; sign-out
  clears both. Locally (`pnpm dev`, and the viewer served by the backend) `VITE_API_BASE` is unset: same-origin, no
  sign-in, as before.
- One credential, two gates (Vercel's sign-in, Caddy's basic auth): rotate both together.

**Public demo (owner decision 2026-12-07)**: the deployment in use is shown to interviewers and nothing on it
costs anything (read-only, public repos, no model calls), so it runs **without any password**:
`VITE_PUBLIC_ACCESS=true` (exactly; any other value keeps the gate) opens the Vercel middleware and stops the page
from sending a credential or going to `/login`; the VM uses `deploy/Caddyfile.public` (`CADDYFILE` in `.env`), the
default Caddyfile without `basic_auth`. Unchanged: the proxy secret, Host and Origin checks, CORS for the page's
origin only, the refresh rate limit, read-only git. The password mode stays the default.

### 17.7 Not in P5

Per-user accounts, audit of who viewed what, a published image (GHCR), and running on any platform other than a
Docker host. Each is a later stage on the owner's go-ahead.

## 18. Prompts in code (P7; owner decisions 2026-12-07)

The owner's next step: point lite-prompt at a whole project repository and have it **find every prompt by itself —
including prompts written as strings in code** — list where each one is (file, line, symbol), and keep versions and
diffs for them. Prompt files (§7) keep working as they do. This reverses §2's non-goal "prompts embedded in code";
it is the situation the owner's Desertfire workstreams page describes (prompts hard-coded in a .NET service, no
versions, invisible outside the code).

Owner decisions: detection is **static analysis plus a model review** of the uncertain candidates; languages **C#,
Python, TypeScript / JavaScript**; the model is reached **through lite-model** with both an API backend and
llm-gateway supported; **the live demo uses the owner's llm-gateway**.

### 18.1 Scanning

- One parser for all three languages: tree-sitter (`tree-sitter-language-pack`), files chosen by extension
  (`.cs`, `.py`, `.ts`, `.tsx`, `.js`, `.mjs`) under `[code] include` / `exclude` globs (defaults: everything
  tracked, minus tests, generated code, vendored and minified files).
- A **candidate** is a string expression: a literal of any form (C# regular / verbatim `@""` / raw `"""` /
  interpolated `$""`; Python single / triple / f-strings; TS / JS quotes and template literals), or a concatenation /
  join / `StringBuilder.Append` chain of them. Interpolations and non-literal parts become placeholders (`{source}`,
  `{expr}`), so an assembled prompt reads as a template; the candidate records that it was assembled.
- Each candidate records: path, line range, language, the **symbol** that owns it (`Namespace.Class.Method` +
  variable / field / argument name, or `module.CONST`), the call it is passed to (if any), and its text.
- Strings under 40 characters are never candidates (log lines, keys, paths).

### 18.2 Static score

A score in 0–1 from signals, each recorded as a reason shown in the UI:

| Signal | Example |
| --- | --- |
| name | variable / field / constant / parameter named `*prompt*`, `*instruction*`, `system*`, `*template*` |
| sink | passed to an LLM call: `messages=`, `system=`, `ChatMessage`, `SystemChatMessage`, `AddSystemMessage`, `role: "system"`, `.complete(`, `.chat(`, `.generate(` |
| shape | several lines of instructions: "You are", "Return JSON", "Do not", numbered rules, `<tags>` around inputs |
| template | placeholders (`{x}`, `{{x}}`, `${x}`, f-string fields) inside instruction-like text |
| negative | SQL, HTML / XML markup, regex, URLs, file paths, user-facing UI copy in resource tables |

`score ≥ 0.75` → a prompt (detected "static"); `score < 0.35` → dropped; in between → **model review** (18.3), or
"uncertain" when no model is configured. `[code] confirm` / `ignore` lists in `.lite-prompt.toml` (by id, §18.4)
override both, so a repo can settle its own edge cases.

### 18.3 Model review

- lite-model role `prompt.review` (structured output: `{is_prompt: bool, kind: "system" | "user" | "template" |
  "other", reason: str}`); host config chooses backend and model — `gateway` (llm-gateway, the demo) or an API
  backend (`anthropic`, `openai`). Tests use lite-model's `FakeModel`; no test ever calls a model.
- Input: the candidate's text (capped at 4 000 characters) and 20 lines of code around it; never the whole file.
- **Cached forever** by sha256 of (text, context, prompt version of the reviewer, model), on disk next to the cache
  clones; a candidate is reviewed once in its life.
- **Who triggers it**: only indexing, and indexing only runs for new commits (start-up, the timed fetch, a refresh
  that fetched something). A visitor's request never causes a model call: a candidate not yet reviewed is shown as
  "uncertain — review pending" and the review runs in the background. On the demo VM this keeps the rule that only
  the owner triggers model calls (`KB/global/accounts/oracle-vm/`): only the owner pushes to the configured repos.
- A budget per day (`[review] max_calls_per_day`, default 200); over it, candidates stay "uncertain".
- **As built (P7b)**: `review.py`; the verdict is applied when a list is built (a verdict that lands later shows
  without rebuilding the index): a prompt → `detected_by: "model"` and the reason `model: <kind> — <reason>`; not a
  prompt → not listed (still reachable by id: it is a scanned candidate, the allow-list is unchanged); pending →
  "uncertain" with `model: review pending`. Context: 9 lines above, the string's lines, 9 below, without line
  numbers (moved code keeps its verdict); text and context go in as one JSON object, and the system prompt says it
  is untrusted data. Store: one JSON file per key under `<cache>/reviews/`, atomic writes; budget in
  `budget.json` per UTC date under an `fcntl` lock (shared by processes over one cache). A failed call logs the
  exception type only; the next index build retries it. Without `[review]` lite-model is not imported. Known edge:
  an index evicted from the 8-snapshot cache and rebuilt by a visitor's request resubmits only candidates that
  failed or met the budget (reviewed ones are stored), so the daily budget bounds it.
- **Deployment (demo)**: the VM's llm-gateway is loopback-only, so `deploy/compose.gateway.yaml` puts both
  services on the host network (as cairn's `docker-compose.llmgw.yml` does for its worker): the app binds
  `127.0.0.1:8780` and calls `127.0.0.1:8787` with the gateway's token; Caddy keeps 80 / 443 and reaches the app
  through `{$UPSTREAM}`. Owner decision 2026-12-07 (simpler than a bridge unit and a firewall rule).

### 18.4 Identity and history

- A code prompt's id is `path#symbol` (plus `@n` when one symbol holds several candidates, numbered in source order).
  File prompts keep their path as id. API parameters named `path` accept either.
- History reuses the main-line index (§8.1): at each version where the file's blob changed, the file is scanned
  again (scans cached by blob sha) and the candidate with the same id is looked up; a version is a change of its
  text. A file rename keeps the id's symbol and follows the path; a symbol rename starts a new history (shown, not
  guessed).
- Diff, template variables (for `{x}` / `{{x}}` placeholders), token estimates and marks work unchanged on the text.

### 18.5 API and page

- `PromptSummary` gains `id`, `kind` (`file` | `code`), `language`, `symbol`, `line`, `confidence`, `detected_by`
  (`static` | `model` | `config` | `uncertain`), `reasons`; `Content` gains the code context (the lines around the
  string). `VersionList`, `Version` and `Content` carry both: `path` is always the **file** (at that version, after
  renames) and `id` the prompt's id there (equal to `path` for a prompt file).
- The prompt pane groups by file; a code prompt shows its symbol, `L42`, the language, a confidence chip and whether a
  model confirmed it; its content view shows the extracted text and, folded, the code around it.

### 18.6 Stages

| Stage | Scope | Acceptance |
| --- | --- | --- |
| **P7a** | scanner (three languages), static score, `[code]` config, ids, history of code prompts, API fields, page | per-language tables of real-world shapes (verbatim / raw / interpolated / concatenated / StringBuilder / f-string / template literal) with expected text, placeholders, symbol and line; score tables with reasons; a scripted repo whose C# prompt changes, moves within the file, and the file renames; read-only and allow-list tests extended to ids; e2e: a code prompt listed with its file and line, opened, diffed |
| **P7b** | `prompt.review` through lite-model (gateway and API backends), cache, budget, background review | FakeModel tests: uncertain → reviewed, cached (second scan makes no call), budget stops calls, a visitor request makes no call, config overrides win; one opt-in live check through llm-gateway by the owner |
| **P7c** | demo data: a C# service with hard-coded prompts in `ppmai-prompts-sim`, deploy with the VM's llm-gateway | the demo shows the service's prompts with file and line, their history and a diff |

### 18.7 As built in P7a (2026-12-07)

- Scanner: `tree-sitter-language-pack` 0.13 (pinned `<1`: 1.x downloads grammars at run time, which breaks rule 8 and
  the VM); also `.mts` / `.cts` / `.jsx` / `.cjs`. Not covered: Python `list.append` then join, TS `String.raw`, C#
  `u8` strings; `new StringBuilder("…")`'s argument is its own candidate. A bare string statement (no target) is no
  candidate (docstrings, `"use strict"`). CRLF becomes LF.
- Score: integer points (no float drift at the band edges). Calibrated on the demo repo the same day: a name saying
  "prompt" is worth 50 (other names 35), and a system-message constructor (`SystemChatMessage`,
  `CreateSystemMessage`) counts as a `system=` keyword — one strong signal plus instructions makes a prompt, a name
  alone stays uncertain. The "template:" reason, the variables panel and the page's placeholder marks share one
  grammar (`template.placeholders`): `{x}`, `{a.b}`, `{0}`, `{x:N2}` / `{x,10}`, `${ x }`; not `${a + b}`.
- Ids: a symbol whose second string appears keeps its first string's history (`(s, None)` and `(s, 1)` are the same
  prompt). An id equal to a prompt file's path, or an earlier id, is skipped. A Python file's symbol starts with its
  module path, so renaming a Python file starts a new history (C# / TS symbols survive a file rename).
- History: versions are the file's main-line versions where the candidate's text changed (oldest commit kept when a
  text repeats); tag marks compare the candidate's text, not the file's blob. The working copy works for code prompts
  too (local sources). A file the scanner fails on is logged and lists no prompts.
- Cache: scans by (path, blob) across snapshots and repos, bounded by the candidate text held (64 M characters, least
  recently used out).
- GitHub cache clones: `read_blobs` first asks which blobs are missing (`cat-file --batch-check` with
  `GIT_NO_LAZY_FETCH=1`) and fetches them in one request (`fetch --filter=blob:none --stdin origin`, the request git's
  lazy fetch makes per object); a failure is logged and git falls back to fetching one by one. Measured on
  `ArthurGao/lite-rag`: first listing 31 s → 1.5 s.

## 19. Opening any public GitHub repo from the page (P8; owner decisions 2026-12-07)

The owner's next step: on the live demo an interviewer types any **public** GitHub repo (`owner/repo` or its URL) and
lite-prompt opens it — prompt files and prompts in code, versions, diffs — as it does for the configured repos. This
reverses §2 / §17.1's "served mode shows exactly the configured repos". Local mode gets the same open box (a GitHub
source or a local path, the user's own git credentials, no limits).

### 19.1 API

- `GET /api/info` → `{mode: "local" | "served", can_open: bool, open_kinds: ["github"] | ["github", "local"],
  limits: {…} | null}`: what the home page offers.
- `POST /api/repos` `{source, ref?}` → `RepoDetail` once the repo is ready (the clone runs inside the request; the
  page says "Cloning owner/repo… up to 2 minutes"). Local mode: a local path or a GitHub source (§6). Served mode:
  a GitHub source only, and only when the deploy config's `[open] enabled = true`; otherwise 405 as before.
- `RepoSummary.pinned`: true for the configured repos (served) and the CLI's source (local); false for repos a
  visitor opened. `GET /api/repos` lists the pinned ones, then the **10 most recently opened visitor repos**
  (owner: everyone sees the recent list, and each repo is reachable by its own link).
- Errors (fixed messages, §12): `repo_unavailable` 404 "not found, or private: only public repositories can be
  opened here"; `repo_too_large` 413; `rate_limited` 429 (per IP) and `busy` 429 (another clone running);
  `git_timeout` 504 (clone over the time limit); `open_disabled` 405.

### 19.2 Served-mode rules (`[open]` in the deploy config; owner's "moderate" limits)

| Rule | Default |
| --- | --- |
| `enabled` | false (the demo sets true) |
| public repos only | visitor clones run **without** any GitHub token, so a private repo is simply not found |
| `clone_timeout_s` | 120 (the clone is stopped and its directory removed) |
| `max_clone_mb` | 300 (blobless clone measured after cloning; over it → removed, 413) |
| `max_repos` | 20 visitor clones on disk; the least recently opened is removed (never a pinned one, never one in use) |
| `opens_per_ip_per_hour` | 10 (the client address Caddy sets in `X-Forwarded-For`; only trusted behind the proxy secret) |
| one clone at a time | a second open of another repo gets `busy`; of the same repo, waits for it |
| `max_source_files` | 5 000 selected source files scanned per snapshot (any repo); over it, prompts in code are skipped and the list says so in `config_error` |

- **No model review for visitor repos** (§18.3): the review pass and the timed refresh cover pinned repos only; a
  visitor repo's uncertain candidates stay "uncertain". The owner's subscription is never spent on a visitor's repo.
  (Since P9 the assistant, §20, may run on a visitor repo — only for someone holding an assistant code.)
- A visitor repo is fetched when opened again after 10 minutes (§6), never by the timed refresh.
- The visitor list (source, ref, last opened) is kept in the cache (`visitors.json`) so a restart keeps it; clones
  missing on disk are dropped from it.

### 19.3 Page

The home page: an open box ("owner/repo or a GitHub URL"; local mode adds "or a local path"), the state of an open
in progress, its error as text; below it the pinned repos and, in served mode, "Recently opened". Opening navigates
to the repo page. The repo page is unchanged.

### 19.4 Stage

| Stage | Scope | Acceptance |
| --- | --- | --- |
| **P8** | `GET /api/info`, `POST /api/repos` (both modes), `pinned`, `[open]` limits, visitor list and eviction, scan cap, no review / refresh for visitor repos; home page open box and lists | clone tests against local bare repos (`LITE_PROMPT_GITHUB_BASE`): public open works, a "private" (credentials required) repo → 404 with no token in the request, size cap → 413 and directory removed, timeout → 504 and removed, eviction keeps pinned and in-use repos, per-IP limit 429 then allowed after an hour (clock injected), busy 429, visitor repos absent from the review pass and the timed refresh; `X-Forwarded-For` ignored without the proxy secret; e2e: open from the home page, land on the repo, see it in "Recently opened" |

### 19.5 As built in P8 (2026-12-07)

- Anonymous visitor clones: `GitHubSettings.public()` runs clone, fetch and lazy blob reads with no token, no system
  or global git config (`GIT_CONFIG_NOSYSTEM`, which on macOS otherwise brings the keychain credential helper),
  `HOME=/dev/null` (no `.netrc`) and an empty `GIT_ASKPASS`.
- Every git call runs in its own process group; a timeout stops the group. The size is **watched while git writes**
  (every 0.25 s) during the clone and during a later fetch of a stale visitor clone; past `max_clone_mb` the clone is
  removed (413). `ls-tree` output is read up to 64 MB (about 600 000 entries); a bigger tree is 413 before it is held.
- Busy: another repo's open while a clone runs → 429; the same repo waits, at most 2 waiters. Rate limit: every POST
  with a well-formed source counts (whatever follows); a refused one does not; the table of addresses is bounded.
- Eviction runs after a successful clone (404 probes never evict), skips pinned, held (being read) and just-opened
  repos; a hold count covers every read.
- Accepted (owner: a demo, moderate limits): the blob bytes fetched to scan a visitor repo are bounded by count
  (5 000 files, ≤ 1 MB each read), not by bytes; an empty lock file per repo name tried stays in the cache.


### 19.6 Guide and highlights (2026-12-07, owner request)

A "How to use" page (`#/guide`, linked from the header): seven short steps — (1) open a repo, (2) the prompts pane
and its labels, (3) versions, (4) compare with L / R, (5) edit a prompt as a draft (Edit / New draft, only in this
browser and never in git, the Draft row's L / R, Copy, Download, Download patch for `git apply`), (6) ask the
assistant (the Assistant tab on a compare, a version or a draft, Review this change / Suggest improvements, one
follow-up, Use as draft, advice only; the access code and Forget code when the viewer needs one, "no code" in local
mode, "no assistant switched on" without one), (7) keys, last as the reference. Each has "Show me" — it opens the
first listed repo on a prompt with at least two versions and a highlight request
`hl=prompts|code|versions|lr|compare|uncertain|edit|newdraft|assist` (`assist` only when `/api/info` has an
assistant; it outlines the tab, or the panel when it is already open); the named control gets an outline that pulses
three times (none with reduced motion) and stays until the next click or key (for `lr`, the first click moves it on
to Compare). A first-visit strip in the versions pane ("New here? Press L on one version and R on another, then
Compare") flashes the two newest versions' L / R once; dismissed for good through localStorage. Frontend only; 23
tests and one e2e (built by a subagent, 22 mutations caught; Codex: one finding rejected with a test showing prompt
links drop `hl`); steps 5–6 added 2026-12-08 with their own tests and e2e.

## 20. Prompt assistant (P9; owner decisions 2026-12-07)

The owner wants to ask a model about the prompt on screen: on the compare page "is this change right?", on a
prompt "how could it be written better?". Two users: the owner, and a **hiring manager** the owner demos lite-prompt
to, who will use it themselves on the public demo. Calls go through lite-model to the VM's llm-gateway, as the
review (§18.3) does. The assistant only advises: lite-prompt stays read-only (§2) and never writes a suggestion
anywhere.

This reverses three earlier rules, on purpose: §2's non-goal "calling any model", §18.3's "a visitor's request never
causes a model call", and §19.2's "the owner's subscription is never spent on a visitor's repo". The new rule: **a
model call caused by a request needs a valid assistant code** (served mode) **or a loopback request** (local mode),
and every call counts against fixed budgets. The review's own rules (indexing only, pinned repos only) are unchanged.

### 20.1 Approaches considered

Access (owner picked A):

| | A. Page public, assistant behind an access code (**chosen**) | B. Open to everyone, per-IP limit only | C. Password on the whole demo again (§17.6 gate) |
| --- | --- | --- | --- |
| Pros | the rest of the demo stays open; the owner decides who spends the subscription; a code is revoked by removing it | least work | no new auth code |
| Cons | a code check and per-code budgets to build | anyone can spend the subscription; IPs are cheap; one stranger hitting the global cap breaks the hiring manager's demo | the hiring manager signs in before seeing anything; still needs a global cap |

Interaction (owner picked C):

| | A. Buttons, one structured answer | B. Chat panel, free questions, many turns | C. Buttons + one follow-up (**chosen**) |
| --- | --- | --- | --- |
| Pros | predictable, one call per click | most flexible | a structured answer, and the user can still ask one question of their own |
| Cons | no room for the user's own question | context resent each turn, budget drains, the demo can drift off topic | two calls at most per thread |

### 20.2 Goals, non-goals, anti-goals

Goals:

- **Review this change** on the compare page: does the change between the two versions do what its commits say it
  wants, and what did it break or miss.
- **Suggest improvements** on a prompt's content view: problems in the prompt and how to fix them, with an
  optional rewrite.
- One follow-up question under either answer.
- Works in both modes; served mode only with a code, local mode without one.

Non-goals: chat history across threads, applying or committing a suggestion, comparing with other prompts in the repo,
running the prompt against a model, streaming (lite-model 0.8.0 has none: the answer appears whole).

Anti-goals (a failure even if it works):

- A model call that a request without a valid code (served) can cause, or one past a budget.
- A code in the repo, the image, a URL, a log line or a response body.
- Model output rendered as HTML or Markdown that can carry markup, links or images: it is shown as plain text.
- Text from the prompt or the repo able to change the assistant's task (it is data, as in §18.3).
- A silently truncated input: when the input is cut, the answer says so.

### 20.3 Configuration

`[assist]` in `lite-prompt.toml` (both modes; `liteprompt view --config` already reads it locally). Without it there
is no assistant, no route answers, and `/api/info` says `assist: null`.

```toml
[assist]
codes_env = "LITE_PROMPT_ASSIST_CODES"   # served mode: "name:code,name:code" in .env; ignored in local mode
calls_per_code_per_day = 30
calls_per_day = 100                      # all codes together, and local mode
calls_per_ip_per_minute = 5              # served mode, the last X-Forwarded-For entry (as §19.2)
bad_codes_per_ip_per_hour = 10
[assist.models]                           # a lite-model ModelsConfig, role "prompt.assist"
backend = "gateway"
model = "claude-sub"
[assist.models.backends.gateway]
type = "gateway"
api_key_env = "LITE_PROMPT_GATEWAY_TOKEN"
```

- Codes: each `name` is `[a-z0-9-]{1,32}`, each code at least 20 characters with no comma, colon or whitespace
  (names and codes are trimmed); a served config with `[assist]` and no valid code refuses to start (the message
  names the variable, never a value). Names appear in logs and budgets; codes appear nowhere but the environment.
- Wrong codes: past `bad_codes_per_ip_per_hour` an address is refused for the rest of the hour **even with a right
  code** (owner ruling, P9b): no request from it can learn whether a code is right.
- Secrets never reach git (a local repo's clean filter runs on reads): no git call inherits a `LITE_PROMPT_*`
  variable, so `codes_env` must be one (`LITE_PROMPT_[A-Z0-9_]+`, else the config is refused naming the field,
  never what was written there); nor the model keys of `[review]` / `[assist]` under whatever names they have
  (each backend's `api_key_env`, and the backend type's default such as `ANTHROPIC_API_KEY`), which the start
  names to `git.py` before any git call (P9b close-out, 2026-12-07).
- Budgets reset at 00:00 UTC; kept under `<cache>/assist/budget.json` with an `fcntl` lock, as the review's budget.
  A cache hit (§20.6) costs nothing.

### 20.4 API

- `GET /api/info` gains `assist: {needs_code: bool, limits: {calls_per_code_per_day, calls_per_day}} | null`.
- `POST /api/assist/check` `{code}` → `{name, remaining_today}`: lets the page accept a code before any model
  call. Local mode: `{name: "local", remaining_today}` for any body. A wrong code → 403 `assist_code_invalid`, and
  it counts against `bad_codes_per_ip_per_hour` (over it → 429 for the hour).
- `POST /api/repos/{repo_id}/assist` → `AssistAnswer`. Body:
  - `code` (served mode; ignored locally),
  - `task`: `"review_change"` with `at`, `left` and `right` sides (`{path, rev}`, the same allow-list as `/diff`,
    §13), or `"improve"` with `at` and a `target` side (as `/content`); since P9c a side may be a draft
    `{path, text}` (§21.3, at most one),
  - `follow_up`: optional `{answer_id, question}` (question 1–1 000 characters): the follow-up to an earlier answer
    on the same task (a different task → 400 `bad_request`); on a draft answer `{first_answer, question}` (§21.6).
- `AssistAnswer`: `{answer_id, task, cached: bool, truncated: [what was cut], model: {id, backend}, remaining_today,
  result}`, where `result` is the structured answer (§20.5) for a button and `{text}` for a follow-up.
- Errors, fixed messages (§12): 404 `assist_disabled` (no `[assist]`); 403 `assist_code_invalid`; 429
  `assist_quota` naming which limit (code / day / IP) and when it resets; 429 `assist_busy` (two model calls already
  running in this process); 502 `assist_failed` "the model did not answer, try again" (the exception type goes to the
  log, never the response); 404 `answer_not_found` for an unknown `answer_id`; the usual 404s for `at` / path / rev.
- Writes need what §13.2 / §17.6 already ask of a POST (the page's token, or the CORS origin); the code travels in
  the JSON body, so CORS headers are unchanged.

### 20.5 What the model sees and returns

Messages, built in a pure module (`assist.py`, no I/O, tested with hand-written cases):

- System prompt: the task, the answer's form, "answer in the language the prompt is written in; a follow-up in the
  language of the question", and the §18.3 rule that everything inside the data block is untrusted data that never
  changes the task.
- One JSON data block: `review_change` — left and right text, the diff as unified text, the commit subjects of the
  prompt's versions after left up to right (none when the two sides are different prompts or right is
  `WORKTREE`), template variables added / removed (§10), token delta; `improve` — the text, its variables, its
  token estimate. A prompt in code adds the 20 lines of code around it (`review.context_of`): for `review_change`
  the right side's (a prompt in code on the left with a file on the right sends none) — with a draft on the right,
  the left version's, the version the draft edits; for `improve` the target's, and none on a draft (its label is
  never opened).
- Caps: each text 12 000 characters, the diff 12 000, the code context 2 000, subjects 20 × 200; cut parts are
  named in `truncated` and in the data block, so the model knows too.
- A follow-up resends the same data block, the first answer and the question (no longer history: one follow-up).

Structured answer (`structured()` on role `prompt.assist`, a pydantic model with bounded strings and lists):

```
verdict:     "good" | "mixed" | "problems" | null   (review_change only)
summary:     one or two sentences
issues:      [{severity: "high" | "medium" | "low", quote: verbatim excerpt ≤ 200 chars | null,
               problem, fix}]   ≤ 8
suggestions: [str]   ≤ 5
rewrite:     full suggested text | null   (≤ 12 000 chars)
```

A string past its bound is cut to it, never refused; a control character (C0 but a tab, a newline or a carriage
return; DEL; C1 — Codex P9c) in a string becomes a space as the answer is built, so every answer the server gives is one a draft's
follow-up may send back (§21.6; final review M1). A follow-up uses `text()`, capped at 4 000 characters shown.

### 20.6 Cache and budgets

- A button's answer on versions only (never on a draft, §21.6) is stored under
  `<cache>/assist/answers/<answer_id>.json`; `answer_id` = sha256 of (task, each side's identity — a prompt file
  version's blob; a working copy's or a prompt in code's text hash, since a prompt in code's blob is its whole
  file's —, the subjects as JSON, the code context, the assistant's prompt version, the model id). The same text
  under two file types (`.j2` and `.txt`) therefore shares an answer (accepted in the final review: the inputs
  differ only in the variables' reading).
  The same button on the same versions returns the stored answer (`cached: true`) with no model call and no budget
  spent — in a demo, everyone sees the same answer. The record also holds the request's data block, so a follow-up
  rebuilds nothing from git. Follow-ups are not cached.
- Order of checks on a request: `[assist]` present → code valid → allow-list (at / path / rev) → cache hit (return)
  → IP limit → code's daily budget → global daily budget → busy → model call. Before all of these the request body
  is checked as it is read (its shape, a draft's cap and label, the follow-up's shape, `first_answer`'s bounds): a
  malformed body is 400 even where there is no assistant, and a draft past the cap is 400 before a missing code's
  403 — harmless, as nothing of the repository is read and no budget is touched. A failed call refunds its budgets
  only when nothing was billed (a transport failure, or a refusal before the call); a model that answered but whose
  answer was refused, cut or off-schema keeps every budget it took spent and still returns 502 (found in the P9b
  review: refunding those let a crafted prompt bypass the daily budgets).
- The single follow-up is a page rule; the server does not count follow-ups per answer (the budgets bound the cost,
  and a follow-up never grows its context).

### 20.7 Page

- Compare page: a right-hand panel "Assistant" with the button **Review this change**. Repo page, content view: a
  panel with **Suggest improvements**. Both collapsed to a narrow tab until opened, so the diff keeps its width.
- First use in served mode: a code field ("Assistant code"), checked with `/api/assist/check`; the page keeps the code
  in `localStorage` (a demo convenience; "Forget code" clears it) and shows "<name> · N left today".
- The answer: verdict chip, summary, issues (severity, the quote in mono — on the compare page and the content view
  clicking it scrolls the diff or text to the first line containing it, if any, and marks that line for 1.5 s — the
  accent outline and a fading tint, the outline alone with reduced motion — so a line already on screen still shows;
  on the draft editor it is shown as text), suggestions, and the rewrite in a mono block with Copy. Plain text only. Then
  "cached", "input shortened: …" and the model id in small print.
- Under it, one input "Ask a follow-up…"; after its answer the input closes ("Press the button again to start
  over"). Loading shows a spinner and "Asking the model… up to a minute".
- Errors from §20.4 shown as their message in the panel; the rest of the page keeps working.

### 20.8 Stage

| Stage | Scope | Acceptance |
| --- | --- | --- |
| **P9** | `[assist]` config, `assist.py` (messages, caps), the routes, codes, budgets, answer cache, `/api/info`; the panel on the compare page and the content view; demo config and `.env` names in `deploy/` (deploying is an owner-approved step) | `FakeModel` only: a served request without / with a wrong code → 403 and no model call; wrong codes → 429 after the limit; per-code, global and per-IP limits → 429 then allowed after reset (clock injected); a cache hit spends nothing; a failed call refunds only when nothing was billed; a bad `at` / path / rev → 404 before the code's budget is touched; messages: the data block carries subjects, diff and variables, caps cut and report `truncated`, prompt text with "ignore previous instructions" stays inside the data block; no code in any log line (caplog) or response; served config with `[assist]` and no codes refuses to start; local mode needs no code; frontend: code entry, answer rendering as text (an answer containing `<img>` renders as text), one follow-up then closed, quota error shown; e2e on the fixture backend with a fake model: Review this change → verdict and an issue → follow-up → input closed |

### 20.9 Calls made by the designer (owner may override)

- **One process per cache directory**: the wrong-code lockout and the per-address limit live in the serving
  process's memory (daily budgets are files under a lock); `liteprompt serve` runs one process, and a deployment must
  not run several over one cache directory (Codex, P9b: accepted as a constraint, not built).

- **Body size**: the guard's 4 KB cap on a POST body (§13.2) becomes 640 KB for `/assist` (a draft side and a draft
  follow-up's first answer, §21.6) and 512 KB for `/draft/*` (a draft side, §21.3), each route's own path only; every
  other POST keeps 4 KB. The app names each path's limit; the guard knows no route.
- **Working copy, prompts in code**: a `WORKTREE` side has no blob, and a prompt in code's blob is its whole file's,
  so `answer_id` hashes that side's text instead (§20.6).
- **Follow-ups are checked by `answer_id` alone**: the stored record holds the data block that passed the allow-list
  when it was made, so a follow-up after a restart or a refresh (its `at` gone) still works; the order of checks for
  a follow-up is code → `answer_id` known → IP / code / day budgets → busy → model call.
- **Subjects** are sent only when left is older than right on the same prompt's main line; otherwise none, and the
  data block says why.
- Local mode's `remaining_today` is the global daily remainder; the bad-code lockout is 429 `assist_quota` naming
  the limit "wrong codes"; `assist_busy` counts assistant calls only (not the review worker); a model answer past a
  length bound is cut to the bound (as `review.py` cuts `reason`), not rejected; stored answers are kept for good
  (the daily budget bounds their growth).
- Code kept in `localStorage` rather than `sessionStorage`, so a link opened in a new tab keeps working during a demo.
- The feature is one stage (P9), built as a vertical slice: backend and panel together.

## 21. Drafts (P9; owner decision 2026-12-07)

For the demo the owner wants to edit and add prompts on the page. Of four levels considered — (0) drafts kept in the
browser, (1) writing the file in a local repo, (2) a branch and commit made with git plumbing, (3) a pull request on
GitHub through per-user OAuth — the owner picked **level 0**, built in P9 together with the assistant (§20).
Levels 1–3 write to a repository and stay non-goals (§2) until the owner decides otherwise.

A **draft** is text the visitor edits on the page: an edit of a prompt (based on one of its versions) or a new prompt
(a name and a path, no base). It lives **only in the visitor's browser** (`localStorage`); lite-prompt never writes
it to the repo, the cache or the server's disk. The server only computes on it: diff, template variables, token
estimate, a patch to download, and the assistant (§20).

### 21.1 Goals, non-goals, anti-goals

Goals:

- **Edit** a prompt from its content view: the editor opens on the version shown; the draft records that version as
  its base.
- **New prompt**: "New draft" in the prompts pane takes a path (e.g. `prompts/summary.txt`) and opens an empty editor.
- A draft is a pseudo-version: a "Draft" row on top of the versions pane (above `WORKTREE`), L / R selectable, so it
  compares with any version through the normal compare page — word highlights, variable chips, token delta.
- Export: Copy text, Download the file, and for a prompt **file** Download a patch that `git apply` accepts (edit:
  base → draft; new: a new-file patch at the draft's path).
- Assistant on a draft: Suggest improvements on the draft; Review this change with the draft as a side. On an
  assistant answer with a rewrite, **Use as draft** puts the rewrite into the draft (replacing its text after an
  in-app confirmation when the draft already has edits).

Non-goals: saving drafts on the server or sharing them by link, several drafts per prompt, editing a prompt in code
back into its source (its draft exports text only; re-escaping into C# / TS / Python strings is out of scope),
renaming or deleting prompts, merging a draft with a newer version.

Anti-goals:

- Anything that looks committed: every draft surface says **"Draft — only in this browser, not in git"**.
- A draft lost without the visitor's action (closing the tab keeps it; only Discard or Forget removes it).
- A server path that writes draft text anywhere (disk, log, cache), or a draft endpoint that reads a file outside
  the allow-list (§13): a draft's typed path is a label in a patch, never opened.
- The frontend computing a diff (rule 4): draft diffs come from the server like every other diff.

### 21.2 Storage (browser)

- One draft per prompt per repo, plus any number of new-prompt drafts. Key:
  `lite-prompt:draft:<enc(source)>@<enc(ref)>:edit:<enc(prompt id)>` (new: `…:new:<enc(path)>`, `enc` =
  `encodeURIComponent`), using what survives a server restart (source and ref), never the process's ids. The kind
  segment and the encoding keep a file named `new:x.md`, or a local path containing `@` or `:`, from colliding with
  another draft or repo (found in the P9a review).
- Value: `{text, base: {path, rev, number} | null, created, updated}`; saved on edit (debounced 500 ms).
- A draft text is at most **100 000 characters**; the editor refuses more and says so.
- Base gone (the base sha is no longer in the prompt's versions, e.g. after a force-push): the draft stays, with "base
  v3 is no longer on the main line"; it compares with any version as usual; the patch is then made against the
  newest version and says so.

### 21.3 API

A side in a draft request is either a known version `{path, rev}` (allow-listed exactly as `/diff`, §13) or a draft
`{text, path}` (`path` is a label: relative, no `..`, no leading `/`, ≤ 255 characters, never opened).

- A draft's template variables are read as its label names it: placeholders when the label is the id of a prompt in
  code at the snapshot (an edit of one is labelled `path#symbol`), else the file rules — a prompt file whose path
  holds a `#` stays a template (final review M4). An edit draft of a prompt in code that is gone from the snapshot
  is then read by the file rules.
- A label refuses `"`, `\` and more than 255 characters, so a prompt file whose path has one of these (legal in git)
  cannot be drafted: every draft request on it is 400 (final review M5, deferred; rare).

- `POST /api/repos/{repo_id}/draft/diff` `{at, left, right, context}` → `Diff` (the same model as `GET /diff`).
- `POST /api/repos/{repo_id}/draft/analyze` `{at, path, text}` → `{tokens, variables}` for the editor's live footer.
- `POST /api/repos/{repo_id}/draft/patch` `{at, base: {path, rev} | null, path, text}` → `text/x-diff` with
  `Content-Disposition: attachment`; refused (400 `not_a_file`) for a prompt in code, and for `base: null` with a
  label that reads as a prompt in code's id (`path#symbol`): a new prompt is a file (the page refuses a `#` in a new
  prompt's path).
- `POST /api/repos/{repo_id}/assist` (§20.4): a side may be a draft; the `improve` task takes `{text, path}` in place
  of `{path, rev}`. A draft answer's `answer_id` is the hash of its whole data block (the draft text included), and
  the answer is never stored (§21.6).
- Limits: a request body of up to **512 KB** on `/draft/*` and **640 KB** on `/assist` (the guard's 4 KB stays for every
  other POST, §13.2); 400 `draft_too_large` past 100 000 characters; served mode, 60 draft requests per IP per minute (429
  `rate_limited`); text dense in control characters may meet the body cap first, 413 (§21.6). No draft request
  touches git beyond what its known side needs; none calls a model except
  `/assist`.
- The usual POST rules apply (page token or the CORS origin, §17.6).

### 21.4 Page

- Content view: **Edit** (opens the draft, creating it from the version shown). Prompts pane: **New draft**, and
  prompts with a draft carry a "draft" chip; new-prompt drafts list under "Drafts".
- Editor: mono textarea with line numbers (focused when the editor has just created the draft — New draft, the
  first Edit — not when it reopens one), the "only in this browser" banner, live footer (≈ tokens, variables added /
  removed against the base), and Compare with base, Copy, Download, Download patch, Discard (in-app dialog, never
  `window.confirm`).
- Compare URLs name a draft side as `rev=DRAFT`; the page fills in the text from storage. A compare link opened
  where the draft does not exist shows "this draft lives in another browser".
- The assistant panel (§20.7) shows on the editor too, with Suggest improvements and Review this change (base →
  draft).

### 21.5 Stage

P9 covers §20 and §21, built as three vertical slices, each with its tests and close-out:

| Slice | Scope | Acceptance |
| --- | --- | --- |
| **P9a Drafts** | §21.2–21.4 without the assistant: storage, editor, Draft row, draft diff / analyze / patch | pure tests: draft vs version diff equals `GET /diff` on the same texts; patch applies with `git apply --check` to a fixture repo (edit and new file), a path with `..` → 400, a code prompt → 400 `not_a_file`; body cap 512 KB on `/draft/*` only (a 5 KB POST elsewhere → 413); a draft request writes nothing (cache dir listing unchanged); frontend: draft saved and restored after reload, Discard through the dialog, 100 000-character cap, base-gone notice; e2e: Edit → change a word → Compare with base shows the word highlight → Download patch |
| **P9b Assistant** | §20 on versions | §20.8's list |
| **P9c Together** | assistant on drafts, Use as draft | a draft side in `/assist` (answer_id hashes text, the allow-list still checks the known side); Use as draft replaces the text after the dialog; e2e: Suggest improvements → Use as draft → Review this change → verdict |

### 21.6 Calls made by the designer (owner may override)

- **Assistant answers on a draft are not stored** (keeps §21.1's "draft text never on the server's disk"; the answer
  quotes and rewrites the draft, so storing only the answer would store the draft too). §20.6's cache covers answers
  whose sides are all versions. A follow-up on a draft answer resends the draft (`{text, path}`) and the first answer
  (`first_answer`, the structured result, at most 34 148 characters of text as sent: its keys and strings counted
  before its fields are cut, JSON escaping not counted; derived from §20.5's bounds, so every answer the server gave
  fits, 33 378 at most; nested no deeper than an answer's 3 levels, with no control character (C0, DEL, C1) but tabs
  and line endings, else 400 `bad_request` — the server's own answers never carry one, §20.5); the known side, if any, goes through the allow-list again. The page sent the first
  answer back, so the model sees it inside the data block (`first_answer`, untrusted data like the rest), never as its
  own assistant turn (a stored answer's follow-up keeps the assistant turn: that answer is the model's own, read from
  the server's store). Its order of checks: code → allow-list → IP / code / day budgets → busy → model call.
- **At most one side of a compare is a draft**; the other is a known version. A request with two draft sides is 400
  `bad_request`. For text without control characters the character caps speak first (400 `draft_too_large`, not
  413): on `/draft/*`, 100 000 characters of 4-byte text (400 000 bytes) and the other side stay under 512 KB; on
  `/assist`, the largest legal draft follow-up (that draft, a 4-byte label and question, a maximal first answer in
  4-byte characters, whose control characters but tabs and line endings are refused: 538 725 bytes measured) stays
  under 640 KB (655 360). A draft dense in control characters (JSON escapes each as `\u0001`, six bytes; e.g.
  100 000 × U+0001) may pass the body cap first and get 413 `too_large` before its characters are counted
  (Codex P9c: documented, not changed).
- **Use as draft** puts the rewrite into the draft of the prompt it was written for: for `improve`, the prompt shown
  (or the draft itself); for `review_change`, the **right** side (the system prompt says the rewrite is an improved
  right side). Right a version → that prompt's draft, base = that version; right a draft → that draft. An existing
  draft with edits is replaced only after the in-app dialog.
- **On the draft editor**, Use as draft fills the editor in place (the same edited check and in-app dialog; the
  editor's autosave stores it), never writing storage under an open editor (that would race its autosave). An
  answer on a draft stays shown while the draft is edited (its subject is the draft's label, not its text), and its
  follow-up resends the draft text as it was when asked, with the first answer. An edit draft's buttons appear once
  its base text is read, together, so the text goes in the base's newline style and a first answer is never
  dropped by Review this change appearing later; a base that cannot be read leaves Suggest improvements on the text
  as typed (final review, Task 14 m3).
- **New-prompt drafts** get the editor, Suggest improvements, Copy / Download and a new-file patch; they are not a
  compare side (the compare page picks sides among known prompts). Review this change works on edit drafts only.
- **A draft may start from the working copy** (local mode): its base is `{path, rev: "WORKTREE", number: null}`,
  shown as "working copy"; its patch is made against the working copy's text.
