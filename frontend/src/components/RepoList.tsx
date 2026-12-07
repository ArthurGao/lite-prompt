import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import type { RepoSummary } from '@/client/types.gen'
import { shortSha } from '@/lib/format'

const NOTHING_OPEN = (
  <>
    No repository open — run <code className="mono">liteprompt view &lt;path&gt;</code>
  </>
)

/** Repositories this viewer has open; `empty` is what to say when there are none. */
export function RepoList({ repos, empty = NOTHING_OPEN }: { repos: RepoSummary[]; empty?: ReactNode }) {
  if (repos.length === 0) return <p className="px-4 py-6 text-ink-2">{empty}</p>
  return (
    <ul className="divide-y divide-rule border-y border-rule bg-surface">
      {repos.map((repo) => (
        <li key={repo.repo_id} className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-4 py-2.5">
          <Link
            to="/repos/$repoId"
            params={{ repoId: repo.repo_id }}
            search={{ at: repo.sha }}
            className="font-medium text-ink underline-offset-2 hover:underline"
          >
            {repo.name}
          </Link>
          <span className="mono text-ink-2">
            {repo.branch ?? 'detached'} · {shortSha(repo.sha)}
          </span>
          <span className="min-w-0 truncate text-muted">{repo.source}</span>
        </li>
      ))}
    </ul>
  )
}
