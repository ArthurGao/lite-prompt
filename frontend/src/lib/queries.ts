import { mutationOptions, queryOptions, skipToken } from '@tanstack/react-query'
import {
  draftAnalyze,
  draftDiff,
  draftPatch,
  getContent,
  getDiff,
  getInfo,
  getRepo,
  listPrompts,
  listRepos,
  listVersions,
} from '@/client/sdk.gen'
import type { DraftPatchRequest, Side } from '@/client/types.gen'
import { writeHeaders } from './token'

/** Query factories over the generated client; every history call names its snapshot (`at`). */

/** What the home page may offer (design §19.1); fixed for the server process's lifetime. */
export function infoQuery() {
  return queryOptions({
    queryKey: ['info'],
    queryFn: async () => (await getInfo({ throwOnError: true })).data,
    staleTime: Infinity,
  })
}

/** The repos on the home page: pinned first, then the recently opened (design §19.1). */
export function reposQuery() {
  return queryOptions({
    queryKey: ['repos'],
    queryFn: async () => (await listRepos({ throwOnError: true })).data,
  })
}

export function repoQuery(repoId: string) {
  return queryOptions({
    queryKey: ['repo', repoId],
    queryFn: async () => (await getRepo({ path: { repo_id: repoId }, throwOnError: true })).data,
  })
}

/** The working-copy pseudo-version (design §8.4). */
export const WORKTREE = 'WORKTREE'

/** Commits at a snapshot never change; the working copy does, and the prompt and version lists
 * carry its state (`modified`, the WORKTREE row), so those re-read after a few seconds. */
const LIVE = 5_000

export function promptsQuery(repoId: string, at: string) {
  return queryOptions({
    queryKey: ['prompts', repoId, at],
    queryFn: async () =>
      (await listPrompts({ path: { repo_id: repoId }, query: { at }, throwOnError: true })).data,
    staleTime: LIVE,
  })
}

/** Disabled until a prompt is chosen (`path` undefined). */
export function versionsQuery(repoId: string, at: string, path: string | undefined) {
  return queryOptions({
    queryKey: ['versions', repoId, at, path],
    queryFn: async () =>
      (
        await listVersions({
          path: { repo_id: repoId },
          query: { at, path: path ?? '' },
          throwOnError: true,
        })
      ).data,
    enabled: path !== undefined,
    staleTime: LIVE,
  })
}

export function contentQuery(repoId: string, at: string, path: string, rev: string) {
  return queryOptions({
    queryKey: ['content', repoId, at, path, rev],
    queryFn: async () =>
      (
        await getContent({
          path: { repo_id: repoId },
          query: { at, path, rev },
          throwOnError: true,
        })
      ).data,
    // the working copy changes on disk; a commit's content never does
    staleTime: rev === WORKTREE ? LIVE : Infinity,
  })
}

export type DiffSides = { leftPath: string; leftRev: string; rightPath: string; rightRev: string }

export function diffQuery(repoId: string, at: string, sides: DiffSides, full: boolean) {
  return queryOptions({
    queryKey: ['diff', repoId, at, sides, full],
    queryFn: async () =>
      (
        await getDiff({
          path: { repo_id: repoId },
          query: {
            at,
            left_path: sides.leftPath,
            left_rev: sides.leftRev,
            right_path: sides.rightPath,
            right_rev: sides.rightRev,
            ...(full ? { context: -1 } : {}),
          },
          throwOnError: true,
        })
      ).data,
    staleTime: sides.leftRev === WORKTREE || sides.rightRev === WORKTREE ? LIVE : Infinity,
  })
}

/**
 * A draft's text in a query key: its length and FNV-1a (32-bit) hash. Keys stay small however long
 * the draft (each keystroke pause makes one), and the text itself is only closed over by the
 * request. Two texts sharing a key would need equal length and hash.
 */
function textDigest(text: string): string {
  let hash = 0x811c9dc5
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i)
    hash = Math.imul(hash, 0x01000193)
  }
  return `${text.length}:${(hash >>> 0).toString(16)}`
}

/** Draft answers are fixed for their inputs; every keystroke pause is a key, so keep few of them. */
const DRAFT_GC = 60_000

/**
 * The draft editor's footer (design §21.4): tokens and variables of `text`. The caller debounces
 * `text` (500 ms). `path` is a label; a prompt in code's id (`path#symbol`) reads placeholders.
 */
export function draftAnalyzeQuery(repoId: string, at: string, path: string, text: string) {
  return queryOptions({
    queryKey: ['draft-analyze', repoId, at, path, textDigest(text)],
    queryFn: async ({ signal }) =>
      (
        await draftAnalyze({
          path: { repo_id: repoId },
          body: { at, path, text },
          headers: writeHeaders(),
          signal, // a superseded keystroke's request is aborted
          throwOnError: true,
        })
      ).data,
    staleTime: Infinity,
    gcTime: DRAFT_GC,
  })
}

/** The draft side of a compare: which side it is, its label and its text (never stored server-side). */
export type DraftSideText = { side: 'left' | 'right'; path: string; text: string }

/**
 * A draft against a known version (`POST /draft/diff`, design §21.3): the same `Diff` as `GET /diff`.
 * Skipped while the known side is not resolved yet (`known` undefined).
 */
export function draftDiffQuery(
  repoId: string,
  at: string,
  known: Side | undefined,
  draft: DraftSideText,
  full: boolean,
) {
  const drafted = { path: draft.path, text: draft.text }
  return queryOptions({
    queryKey: ['draft-diff', repoId, at, known, draft.side, draft.path, textDigest(draft.text), full],
    queryFn: known
      ? async ({ signal }) =>
          (
            await draftDiff({
              path: { repo_id: repoId },
              body: {
                at,
                left: draft.side === 'left' ? drafted : known,
                right: draft.side === 'right' ? drafted : known,
                ...(full ? { context: -1 } : {}),
              },
              headers: writeHeaders(),
              signal,
              throwOnError: true,
            })
          ).data
      : skipToken,
    staleTime: known?.rev === WORKTREE ? LIVE : Infinity,
    gcTime: DRAFT_GC,
  })
}

/** A draft's patch (`POST /draft/patch`, design §21.3): the `text/x-diff` body as text. */
export function draftPatchMutation(repoId: string) {
  return mutationOptions({
    mutationFn: async (body: DraftPatchRequest) =>
      (
        await draftPatch({
          path: { repo_id: repoId },
          body,
          headers: writeHeaders(),
          parseAs: 'text',
          throwOnError: true,
        })
      ).data,
  })
}
