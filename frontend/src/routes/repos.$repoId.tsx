import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Outlet, createFileRoute, useNavigate } from '@tanstack/react-router'
import { useEffect } from 'react'
import { refreshRepo } from '@/client/sdk.gen'
import { LoadError, Loading, Notice } from '@/components/ui'
import { errorMessage } from '@/lib/errors'
import { shortSha } from '@/lib/format'
import { repoQuery } from '@/lib/queries'
import { optionalString } from '@/lib/search'
import { writeHeaders } from '@/lib/token'
import { SnapshotContext } from '@/lib/snapshot'

type RepoSearch = { at?: string }

/**
 * Every page of one repo. The URL's `at` is the snapshot the page reads; without one, the current
 * snapshot is written into the URL. When the ref moves, the page keeps reading its snapshot and
 * says so until the user refreshes (design §5).
 */
export const Route = createFileRoute('/repos/$repoId')({
  validateSearch: (search: Record<string, unknown>): RepoSearch => ({
    at: optionalString(search.at),
  }),
  component: RepoLayout,
})

function RepoLayout() {
  const { repoId } = Route.useParams()
  const { at } = Route.useSearch()
  const navigate = useNavigate()
  const repo = useQuery(repoQuery(repoId))
  const current = repo.data?.sha

  useEffect(() => {
    if (!at && current) {
      void navigate({ to: '.', search: (prev: object) => ({ ...prev, at: current }), replace: true })
    }
  }, [at, current, navigate])

  // POST /refresh fetches a GitHub source (at most once a minute) and re-resolves the ref; the
  // page then moves to the snapshot it answers with (design §5, §12).
  const queryClient = useQueryClient()
  const refresh = useMutation({
    mutationFn: async () =>
      (await refreshRepo({ path: { repo_id: repoId }, headers: writeHeaders(), throwOnError: true }))
        .data,
    onSuccess: async (latest) => {
      queryClient.setQueryData(repoQuery(repoId).queryKey, latest)
      await navigate({ to: '.', search: (prev: object) => ({ ...prev, at: latest.sha }) })
    },
  })

  // a failed re-read keeps the page it was showing; the notice reports the failure
  if (!repo.data) {
    if (repo.isError) return <LoadError what="the repository" error={repo.error} />
    return <Loading what="the repository" />
  }
  if (!at) return <Loading what="the current snapshot" />

  const moved = repo.data.sha !== at
  return (
    <SnapshotContext.Provider value={{ repo: repo.data, at }}>
      <div className="flex min-h-0 flex-1 flex-col">
        {moved && (
          <Notice tone="warn" className="m-2 mb-0">
            <span>
              Ref moved — {repo.data.branch ?? repo.data.ref} is now{' '}
              <span className="mono">{shortSha(repo.data.sha)}</span>; this page still shows{' '}
              <span className="mono">{shortSha(at)}</span>.
            </span>
            <button
              type="button"
              onClick={() => refresh.mutate()}
              disabled={refresh.isPending}
              className="rounded border border-warn-mark/60 bg-raised px-2 py-0.5 font-medium text-warn-text hover:bg-warn-wash disabled:opacity-60"
            >
              Refresh
            </button>
            {refresh.isError && <span>Refresh failed: {errorMessage(refresh.error)}</span>}
          </Notice>
        )}
        <Outlet />
      </div>
    </SnapshotContext.Provider>
  )
}
