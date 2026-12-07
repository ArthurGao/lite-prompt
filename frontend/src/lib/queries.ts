import { queryOptions } from '@tanstack/react-query'
import {
  getContent,
  getDiff,
  getInfo,
  getRepo,
  listPrompts,
  listRepos,
  listVersions,
} from '@/client/sdk.gen'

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
