import { useQuery } from '@tanstack/react-query'
import { createFileRoute } from '@tanstack/react-router'
import { listRepos } from '@/client/sdk.gen'
import { RepoList } from '@/components/RepoList'
import { errorMessage } from '@/lib/errors'

export const Route = createFileRoute('/')({ component: Home })

function Home() {
  const repos = useQuery({
    queryKey: ['repos'],
    queryFn: async () => (await listRepos({ throwOnError: true })).data,
  })
  if (repos.isPending) return <p className="px-4 py-6 text-muted">Loading…</p>
  if (repos.isError) {
    return <p className="px-4 py-6 text-del-text">Cannot load the repositories: {errorMessage(repos.error)}</p>
  }
  return (
    <section aria-label="Open repositories" className="mx-auto max-w-[1200px] py-4">
      <h1 className="px-4 pb-2 text-[11px] font-semibold tracking-wider text-muted uppercase">
        Repositories
      </h1>
      <RepoList repos={repos.data} />
    </section>
  )
}
