import { useCallback, useMemo, useSyncExternalStore } from 'react'

/**
 * Drafts live only in this browser's `localStorage` (design §21.2): one per prompt per repo plus
 * any number of new-prompt drafts, keyed by what survives a server restart (source and ref).
 * Storage can be blocked or full; no function here throws because of it.
 */

/** A draft side's `rev` in compare URLs and picks (design §21.4). */
export const DRAFT = 'DRAFT'

/** How a draft side is named on the page: its versions row, `L` / `R`, compare headers. */
export const DRAFT_LABEL = 'Draft'

/** Where a draft side names a draft this browser does not have (design §21.4). */
export const DRAFT_ELSEWHERE =
  'Not here: this draft lives in another browser. Drafts are kept only in the browser they were written in.'

type Picks = { left?: string; right?: string }

/**
 * The L / R picks after picking `rev` for `side`, with at most one draft side (§21.6): picking the
 * draft on one side moves it there from the other, which takes this side's earlier pick.
 */
export function pickSide<T extends Picks>(picks: T, side: 'left' | 'right', rev: string): T {
  const other = side === 'left' ? 'right' : 'left'
  const next: T = { ...picks, [side]: rev }
  if (rev === DRAFT && picks[other] === DRAFT) next[other] = picks[side]
  return next
}

/** Longest draft text, in characters (§21.2). */
export const MAX_DRAFT_CHARS = 100_000

const PREFIX = 'lite-prompt:draft:'

/** Where a draft started: `rev` is a commit sha, or `'WORKTREE'` (number null) for the working copy. */
export type DraftBase = { path: string; rev: string; number: number | null }

export type Draft = { text: string; base: DraftBase | null; created: string; updated: string }

export type SaveResult = 'saved' | 'too_large' | 'unavailable'

type RepoIdentity = { source: string; ref: string }

const enc = encodeURIComponent

/** `source` and `ref` are percent-encoded, so `@` and `:` inside them never blur the key's parts. */
function repoPrefix(repo: RepoIdentity): string {
  return `${PREFIX}${enc(repo.source)}@${enc(repo.ref)}:`
}

export function draftKey(repo: RepoIdentity, promptId: string): string {
  return `${repoPrefix(repo)}edit:${enc(promptId)}`
}

export function newDraftKey(repo: RepoIdentity, path: string): string {
  return `${repoPrefix(repo)}new:${enc(path)}`
}

function isDraft(value: unknown): value is Draft {
  if (typeof value !== 'object' || value === null) return false
  const v = value as Record<string, unknown>
  if (typeof v.text !== 'string' || typeof v.created !== 'string' || typeof v.updated !== 'string') return false
  if (v.base === null) return true
  if (typeof v.base !== 'object') return false
  const b = v.base as Record<string, unknown>
  return typeof b.path === 'string' && typeof b.rev === 'string' && (b.number === null || typeof b.number === 'number')
}

function parseDraft(raw: string | null): Draft | null {
  if (raw === null) return null
  try {
    const value: unknown = JSON.parse(raw)
    return isDraft(value) ? value : null
  } catch {
    return null
  }
}

/** The raw stored value, or null when there is none or storage is blocked. */
function readRaw(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

/** Sets (`value`) or removes (null) one key; false when storage refused (full, or blocked). */
function write(key: string, value: string | null): boolean {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
    return true
  } catch {
    return false
  }
}

/** The stored draft, or null when there is none, it is corrupt, or storage is blocked. */
export function loadDraft(key: string): Draft | null {
  return parseDraft(readRaw(key))
}

export function saveDraft(key: string, draft: Draft): SaveResult {
  if (draft.text.length > MAX_DRAFT_CHARS) return 'too_large'
  if (!write(key, JSON.stringify(draft))) return 'unavailable' // quota exceeded, or Safari private mode
  notify()
  return 'saved'
}

export function discardDraft(key: string): void {
  if (write(key, null)) notify() // blocked storage: nothing was kept to discard
}

/** An edit draft (`promptId` set, `path` the same id) or a new-prompt draft (`promptId` null). */
export type DraftEntry = { key: string; promptId: string | null; path: string; draft: Draft }

/** Every draft of this repo, read from storage now. */
export function listDrafts(repo: RepoIdentity): DraftEntry[] {
  const prefix = repoPrefix(repo)
  const entries: DraftEntry[] = []
  try {
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (key === null || !key.startsWith(prefix)) continue
      const draft = loadDraft(key)
      if (draft === null) continue
      const rest = key.slice(prefix.length)
      const kind = rest.startsWith('new:') ? 'new' : rest.startsWith('edit:') ? 'edit' : null
      if (kind === null) continue
      const name = decodeURIComponent(rest.slice(kind.length + 1))
      entries.push({ key, promptId: kind === 'edit' ? name : null, path: name, draft })
    }
  } catch {
    return []
  }
  return entries
}

/** Longest draft path label, in characters (the server's `check_label`, design §21.3). */
const MAX_PATH_CHARS = 255

/**
 * Why `path` cannot name a new prompt, or null when it can. The server's label rules (relative, no
 * empty, `.` or `..` segment, no control character, backslash or double quote, 1–255 characters),
 * plus no `#`: a new prompt is a file, and `#` marks a prompt in code's id.
 */
export function newDraftPathError(path: string): string | null {
  const length = [...path].length // code points, as the server counts
  if (length === 0 || length > MAX_PATH_CHARS) return 'A draft path is 1 to 255 characters.'
  const forbidden = (c: string) => c < '\x20' || c === '\x7f' || c === '\\' || c === '"'
  if ([...path].some(forbidden)) {
    return 'A draft path has no control character, backslash or double quote.'
  }
  if (path.split('/').some((part) => part === '' || part === '.' || part === '..')) {
    return 'A draft path is relative, with no empty, “.” or “..” segment.'
  }
  if (path.includes('#')) return 'A new prompt is a file: its path has no “#”.'
  return null
}

/**
 * A textarea hands back LF; when the base prompt uses CRLF, give the draft CRLF too, so a
 * one-word edit does not diff as every line changed. Existing CRLF is never doubled.
 */
export function withBaseNewlines(text: string, baseText: string | null): string {
  if (baseText === null || !baseText.includes('\r\n')) return text
  return text.replace(/\r?\n/g, '\r\n')
}

/**
 * Whether a draft differs from where it started: an edit's text from its base's text (in the
 * base's newline style), a new prompt's from empty. A base whose text cannot be read counts as
 * edited, so the visitor is asked before the draft is replaced.
 */
export function draftEdited(text: string, base: DraftBase | null, baseText: string | null): boolean {
  if (base === null) return text !== ''
  return baseText === null || withBaseNewlines(text, baseText) !== baseText
}

/** Where Use as draft puts a rewrite: a prompt's draft on `base`, or the draft stored under `key`. */
export type DraftTarget = { promptId: string; base: DraftBase } | { key: string }

/** How Use as draft went: done, declined in the dialog, the keyed draft gone, or not saved. */
export type UseAsDraftResult = 'saved' | 'cancelled' | 'missing' | Exclude<SaveResult, 'saved'>

/**
 * Use as draft (design §21.1, §21.6): puts `rewrite`, as the model wrote it, into the target's
 * draft. A prompt's target becomes its draft on `base`; a keyed draft keeps its base and creation
 * time. An existing draft with edits (`draftEdited`, its base's text read through `readBase`) is
 * replaced only once `confirm()` resolves true; one without edits, or none, at once.
 *
 * Not a React hook, so not called `useAsDraft`: the hooks lint rule would refuse its calls from
 * event handlers.
 */
export async function rewriteToDraft(
  repo: RepoIdentity,
  target: DraftTarget,
  rewrite: string,
  confirm: () => Promise<boolean>,
  readBase: (base: DraftBase) => Promise<string | null>,
): Promise<UseAsDraftResult> {
  const keyed = 'key' in target
  const key = keyed ? target.key : draftKey(repo, target.promptId)
  const existing = loadDraft(key)
  if (keyed && existing === null) return 'missing' // discarded in another tab meanwhile
  // a keyed draft keeps its base and creation time; a prompt's becomes a draft on the target's base
  const { base, created } = keyed ? existing! : { base: target.base, created: new Date().toISOString() }
  if (existing !== null) {
    const baseText = existing.base === null ? null : await readBase(existing.base)
    if (draftEdited(existing.text, existing.base, baseText) && !(await confirm())) return 'cancelled'
  }
  return saveDraft(key, { text: rewrite, base, created, updated: new Date().toISOString() })
}

// Every change to the drafts reaches the hooks below: this tab's own saves and discards through
// `notify`, other tabs' through the `storage` event. `generation` counts them, so `useDrafts`
// lists storage again only after one.
const listeners = new Set<() => void>()
let generation = 0

function notify(): void {
  generation += 1
  for (const listener of listeners) listener()
}

function subscribe(onChange: () => void): () => void {
  if (listeners.size === 0) window.addEventListener('storage', notify) // another tab wrote
  listeners.add(onChange)
  return () => {
    listeners.delete(onChange)
    if (listeners.size === 0) window.removeEventListener('storage', notify)
  }
}

/** The draft under `key`, kept in step with this tab and others, and how to save or discard it. */
export function useDraft(key: string): [Draft | null, (draft: Draft) => SaveResult, () => void] {
  const raw = useSyncExternalStore(subscribe, () => readRaw(key))
  const draft = useMemo(() => parseDraft(raw), [raw])
  const save = useCallback((next: Draft) => saveDraft(key, next), [key])
  const discard = useCallback(() => discardDraft(key), [key])
  return [draft, save, discard]
}

/** Every draft of this repo (`listDrafts`), read again only after a draft changed here or elsewhere. */
export function useDrafts(repo: RepoIdentity): DraftEntry[] {
  const seen = useSyncExternalStore(subscribe, () => generation)
  const { source, ref } = repo
  // `seen` is the dependency that re-reads storage
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => listDrafts({ source, ref }), [source, ref, seen])
}
