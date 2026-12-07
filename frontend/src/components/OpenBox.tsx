import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from '@tanstack/react-router'
import { type FormEvent, useId, useState } from 'react'
import { openRepo } from '@/client/sdk.gen'
import type { AppInfo, OpenLimits } from '@/client/types.gen'
import { byCode, errorCode, errorMessage } from '@/lib/errors'
import { duration, shortDuration } from '@/lib/format'
import { repoQuery, reposQuery } from '@/lib/queries'
import { writeHeaders } from '@/lib/token'

/** A friendly first sentence per error code of POST /api/repos (design §19.1); the server's
 * own message follows it. */
const LEAD: Record<string, string> = {
  repo_unavailable: 'Repository not found.',
  repo_too_large: 'Repository too large to open here.',
  rate_limited: 'Too many opens from your address; try again later.',
  busy: 'Another repository is being cloned; try again in a minute.',
  git_timeout: 'The clone took too long and was stopped.',
  open_disabled: 'Opening repositories is turned off on this viewer.',
  bad_request: 'Not a source this viewer can open.',
}
const DEFAULT_LEAD = 'Could not open the repository.'

/**
 * What the page says while an open runs; never a spinner without text (frontend rule 8). Where
 * a local path may be typed, only the backend knows whether the text is one (an existing path
 * wins, design §6), so the line does not guess.
 */
function progress(source: string, info: AppInfo): string {
  if (info.open_kinds.includes('local')) return `Opening ${source}… a GitHub clone can take a few minutes`
  const wait = info.limits ? `up to ${duration(info.limits.clone_timeout_s)}` : 'a few minutes'
  return `Cloning ${source}… this can take ${wait}`
}

function limitsLine(limits: OpenLimits): string {
  return [
    'Public repositories only',
    `up to ${limits.max_clone_mb} MB`,
    `clones over ${shortDuration(limits.clone_timeout_s)} are stopped`,
  ].join(' · ')
}

/**
 * The home page's open box (design §19.3): a GitHub source, or in local mode also a local path.
 * The POST returns once the clone is done; then the page moves to the repo. The write carries
 * the page token when the viewer served the page (local / same-origin served mode) and, on the
 * Vercel page, the credential the API client adds (`lib/api.ts`, design §17.6).
 */
export function OpenBox({ info }: { info: AppInfo }) {
  const [source, setSource] = useState('')
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const ids = useId()
  const open = useMutation({
    mutationFn: async (text: string) =>
      (await openRepo({ body: { source: text }, headers: writeHeaders(), throwOnError: true })).data,
    onSuccess: async (repo) => {
      queryClient.setQueryData(repoQuery(repo.repo_id).queryKey, repo)
      // read again when the home page shows next, not now, as the page moves away
      void queryClient.invalidateQueries({ queryKey: reposQuery().queryKey, refetchType: 'none' })
      await navigate({ to: '/repos/$repoId', params: { repoId: repo.repo_id }, search: { at: repo.sha } })
    },
  })

  const typed = source.trim()
  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (typed && !open.isPending) open.mutate(typed)
  }
  const placeholder = info.open_kinds.includes('local')
    ? 'owner/repo, a GitHub URL or a local path'
    : 'owner/repo or a GitHub URL'
  const limits = info.limits // served mode only

  return (
    <form onSubmit={submit} aria-label="Open a repository" className="px-4 pb-5">
      <div className="flex gap-2">
        <input
          type="text"
          aria-label="Repository to open"
          aria-describedby={[
            open.isPending && `${ids}-state`,
            open.isError && `${ids}-error`,
            limits && `${ids}-limits`,
          ]
            .filter(Boolean)
            .join(' ')}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck={false}
          value={source}
          onChange={(event) => setSource(event.target.value)}
          disabled={open.isPending}
          className="mono min-w-0 flex-1 rounded border border-rule-strong bg-surface px-2.5 py-1.5 text-ink placeholder:text-muted disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={open.isPending || !typed}
          className="rounded bg-ink px-3 py-1.5 font-medium text-surface disabled:opacity-60"
        >
          Open
        </button>
      </div>
      {/* always mounted, so screen readers announce the text when it appears */}
      <p id={`${ids}-state`} role="status" className="pt-2 text-ink-2 empty:pt-0">
        {open.isPending ? progress(open.variables, info) : ''}
      </p>
      {open.isError && (
        <p id={`${ids}-error`} role="alert" className="pt-2 text-del-text">
          <span className="font-medium">{byCode(LEAD, errorCode(open.error)) ?? DEFAULT_LEAD}</span>{' '}
          {errorMessage(open.error)}
        </p>
      )}
      {limits && (
        <p id={`${ids}-limits`} className="pt-2 text-muted">
          {limitsLine(limits)}
        </p>
      )}
    </form>
  )
}
