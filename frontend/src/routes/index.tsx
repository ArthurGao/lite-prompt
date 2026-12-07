import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import type { AppInfo } from '@/client/types.gen'
import { OpenBox } from '@/components/OpenBox'
import { RepoList } from '@/components/RepoList'
import { LoadError, Loading } from '@/components/ui'
import { infoQuery, reposQuery } from '@/lib/queries'

export const Route = createFileRoute('/')({ component: Home })

const TITLE = 'px-4 pb-2 text-[11px] font-semibold tracking-wider text-muted uppercase'

/** Home (design §19.3): the open box when the viewer can open repos, then the repo lists. */
function Home() {
  // without an answer from /api/info (an older API, a failure) the page offers no open box
  const info = useQuery(infoQuery()).data
  return (
    <div className="mx-auto max-w-[1200px] py-4">
      {info?.can_open && <OpenBox info={info} />}
      <RepoSections info={info} />
    </div>
  )
}

/** The pinned repos, then "Recently opened": repos opened from this page (by visitors, in
 * served mode). */
function RepoSections({ info }: { info: AppInfo | undefined }) {
  const repos = useQuery(reposQuery())
  if (repos.isPending) return <Loading what="the repositories" />
  if (repos.isError) return <LoadError what="the repositories" error={repos.error} />
  // a repo without `pinned` (an API before P8) is pinned: that was the only kind
  const pinned = repos.data.filter((repo) => repo.pinned !== false)
  const recent = repos.data.filter((repo) => repo.pinned === false)
  return (
    <>
      {(pinned.length > 0 || recent.length === 0) && (
        <section aria-labelledby="home-pinned">
          <h1 id="home-pinned" className={TITLE}>
            Repositories
          </h1>
          <RepoList
            repos={pinned}
            empty={info?.can_open ? 'No repository open yet — open one above.' : undefined}
          />
        </section>
      )}
      {recent.length > 0 && (
        <section aria-labelledby="home-recent" className="pt-5">
          <h2 id="home-recent" className={TITLE}>
            Recently opened
          </h2>
          {info?.mode === 'served' && (
            <p className="px-4 pb-2 text-muted">Repositories opened by visitors.</p>
          )}
          <RepoList repos={recent} />
        </section>
      )}
    </>
  )
}
