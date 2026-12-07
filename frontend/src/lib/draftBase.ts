import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { useCallback } from 'react'
import type { Side, Version } from '@/client/types.gen'
import { type DraftBase, type UseAsDraftResult, draftKey, rewriteToDraft } from './drafts'
import { shortSha, versionLabel } from './format'
import { versionByRev } from './prompts'
import { WORKTREE, contentQuery, versionsQuery } from './queries'
import { useSnapshot } from './snapshot'

/** What `useDraftBase` resolves; no query objects, only what the editor and compare page show. */
export type DraftBaseState = {
  /** The prompt's versions once read; undefined while loading, and for a working-copy or no base. */
  versions: readonly Version[] | undefined
  /** The prompt's newest commit version: the fallback when the base is gone. */
  newest: Version | undefined
  /** The base sha is no longer among the prompt's versions (e.g. after a force-push). */
  gone: boolean
  /** The version compared and patched against: null for a new prompt, undefined until known. */
  known: Side | null | undefined
  /** The text whose newline style a draft takes (`withBaseNewlines`); null without a readable base. */
  baseText: string | null
  /** Why the prompt's versions cannot be read, when they cannot. */
  versionsError: Error | null
  /** Why the known version's text cannot be read, when it cannot. */
  contentError: Error | null
  /** The base cannot be resolved or read: no compare with it, no patch. */
  broken: boolean
  /** Not resolved or read yet (or broken). */
  unread: boolean
}

/**
 * What an edit draft is compared and patched against (design §21.2): its base, or — when the base
 * sha is no longer among the prompt's versions (a force-push) — the newest version. The editor and
 * the compare page read it the same way, so a draft diffs alike in both.
 */
export function useDraftBase(repoId: string, at: string, base: DraftBase | null): DraftBaseState {
  const checkBase = base !== null && base.rev !== WORKTREE
  const versions = useQuery({ ...versionsQuery(repoId, at, base?.path), enabled: checkBase })
  const list = checkBase ? versions.data?.versions : undefined
  const newest = list?.find((v) => v.kind === 'commit')
  const gone = checkBase && list !== undefined && versionByRev(list, base.rev) === undefined
  let known: Side | null | undefined
  if (base === null) known = null
  else if (!checkBase) known = { path: base.path, rev: base.rev }
  else if (list === undefined) known = undefined
  else if (gone) known = newest && { path: base.path, rev: newest.rev }
  else known = { path: base.path, rev: base.rev }

  const content = useQuery({
    ...contentQuery(repoId, at, known?.path ?? '', known?.rev ?? ''),
    enabled: !!known,
  })
  const versionsError = checkBase ? versions.error : null
  const contentError = known ? content.error : null
  return {
    versions: list,
    newest,
    gone,
    known,
    baseText: known ? (content.data?.text ?? null) : null,
    versionsError,
    contentError,
    broken: versionsError !== null || (gone && newest === undefined) || contentError !== null,
    unread: known === undefined || (known !== null && !content.isSuccess),
  }
}

/**
 * What a draft is based on, wherever it is named (page header, versions row, compare side and
 * picker): "new prompt", "based on working copy", "based on v2 · 2222222", or — when `versions`
 * (the prompt's, once read) no longer hold the base sha — "base v5 is no longer on the main line"
 * (design §21.2). While `versions` is undefined nothing is said about the main line.
 */
export function describeBase(base: DraftBase | null, versions?: readonly Version[]): string {
  if (base === null) return 'new prompt'
  if (base.rev === WORKTREE) return 'based on working copy'
  const label = versionLabel({ kind: 'commit', number: base.number })
  if (versions && versionByRev(versions, base.rev) === undefined) {
    return `base ${label} is no longer on the main line`
  }
  return `based on ${label} · ${shortSha(base.rev)}`
}

/** A draft's base on `version` of the prompt at `path`: what Edit and Use as draft record (design §21.2). */
export function baseOf(path: string, version: Version): DraftBase {
  return { path, rev: version.rev, number: version.number }
}

/** Use as draft on an answer's rewrite; the panel asks through `confirm` (its in-app dialog). */
export type UseAsDraft = (rewrite: string, confirm: () => Promise<boolean>) => Promise<UseAsDraftResult>

/**
 * Use as draft from a page that is not the draft's editor (design §21.6): `forPrompt(promptId,
 * base)` puts a rewrite into that prompt's draft on `base` — or, without `base`, into the draft it
 * already has — then opens the editor on it.
 */
export function useRewriteToDraft(repoId: string, at: string): (promptId: string, base?: DraftBase) => UseAsDraft {
  const { repo } = useSnapshot()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  return useCallback(
    (promptId, base) => async (rewrite, confirm) => {
      const readBase = async (from: DraftBase) => {
        try {
          return (await queryClient.fetchQuery(contentQuery(repoId, at, from.path, from.rev))).text
        } catch {
          return null // gone or unreadable: counted as edited, so the visitor is asked
        }
      }
      const target = base ? { promptId, base } : { key: draftKey(repo, promptId) }
      const result = await rewriteToDraft(repo, target, rewrite, confirm, readBase)
      if (result === 'saved') {
        void navigate({ to: '/repos/$repoId/draft', params: { repoId }, search: { at, path: promptId } })
      }
      return result
    },
    [repoId, at, repo, queryClient, navigate],
  )
}
