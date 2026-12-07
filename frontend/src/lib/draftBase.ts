import { useQuery } from '@tanstack/react-query'
import type { Side, Version } from '@/client/types.gen'
import type { DraftBase } from './drafts'
import { shortSha, versionLabel } from './format'
import { versionByRev } from './prompts'
import { WORKTREE, contentQuery, versionsQuery } from './queries'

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
