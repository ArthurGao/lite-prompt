import { useQuery } from '@tanstack/react-query'
import { Link, Outlet, createRootRoute, useMatch } from '@tanstack/react-router'
import { apiBase, publicAccess, signOut } from '@/lib/api'
import { shortSha } from '@/lib/format'
import { repoQuery } from '@/lib/queries'

export const Route = createRootRoute({
  component: Shell,
  notFoundComponent: () => (
    <p className="px-4 py-6 text-ink-2">
      No such page.{' '}
      <Link to="/" className="underline">
        Back to the start
      </Link>
      .
    </p>
  ),
})

/** The open repo in the header: name and the snapshot the page reads (`branch · sha`). */
function RepoCrumbs({ repoId, at }: { repoId: string; at: string | undefined }) {
  const repo = useQuery(repoQuery(repoId))
  if (!repo.data) return null
  const sha = at ?? repo.data.sha
  return (
    <>
      <Link
        to="/repos/$repoId"
        params={{ repoId }}
        search={{ at: sha }}
        className="text-ink-2 hover:text-ink"
      >
        {repo.data.name}
      </Link>
      <span className="mono rounded bg-canvas px-1.5 py-0.5 text-ink-2" title={sha}>
        {repo.data.branch ?? 'detached'} · {shortSha(sha)}
      </span>
    </>
  )
}

function Shell() {
  const repoMatch = useMatch({ from: '/repos/$repoId', shouldThrow: false })
  return (
    <div className="flex h-screen flex-col">
      <header className="z-20 flex-none border-b border-rule bg-surface">
        <div className="flex h-11 items-center gap-4 px-4">
          <Link to="/" className="font-semibold tracking-tight text-ink">
            lite-prompt
          </Link>
          <Link to="/guide" className="text-ink-2 hover:text-ink [&.active]:text-ink">
            How to use
          </Link>
          {repoMatch && <RepoCrumbs repoId={repoMatch.params.repoId} at={repoMatch.search.at} />}
          {apiBase() && !publicAccess() && (
            <button
              type="button"
              onClick={() => void signOut()}
              className="ml-auto text-ink-2 hover:text-ink"
            >
              Sign out
            </button>
          )}
        </div>
      </header>
      <main className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <Outlet />
      </main>
    </div>
  )
}
