import { useQuery } from '@tanstack/react-query'
import { createFileRoute, useNavigate } from '@tanstack/react-router'
import type { Version } from '@/client/types.gen'
import { ContentError, PromptText } from '@/components/PromptText'
import { PromptsPane } from '@/components/PromptsPane'
import { TokenEstimate } from '@/components/TokenEstimate'
import { VariableChips } from '@/components/VariableChips'
import { type Side, VersionsPane } from '@/components/VersionsPane'
import { LoadError, Loading, MarkChip, WorktreeBadge } from '@/components/ui'
import { versionLabel, versionSha } from '@/lib/format'
import { useNextPreviousKeys } from '@/lib/keys'
import { contentQuery, promptsQuery, versionsQuery } from '@/lib/queries'
import { optionalString } from '@/lib/search'
import { useSnapshot } from '@/lib/snapshot'

type RepoPageSearch = { path?: string; rev?: string; left?: string; right?: string }

/**
 * The repo page: prompts · versions · content (design §14). The selected prompt, version and the
 * L / R picks live in the URL; without them the first prompt, its newest version and "previous
 * vs selected" are shown.
 */
export const Route = createFileRoute('/repos/$repoId/')({
  validateSearch: (search: Record<string, unknown>): RepoPageSearch => ({
    path: optionalString(search.path),
    rev: optionalString(search.rev),
    left: optionalString(search.left),
    right: optionalString(search.right),
  }),
  component: RepoPage,
})

/** The default left side: the commit version just older than `rev`. */
function olderCommit(versions: Version[], rev: string | undefined): string | undefined {
  const at = versions.findIndex((v) => v.rev === rev)
  if (at < 0) return undefined
  return versions.slice(at + 1).find((v) => v.kind === 'commit')?.rev
}

function RepoPage() {
  const { repoId } = Route.useParams()
  const search = Route.useSearch()
  const { at } = useSnapshot()
  const navigate = useNavigate({ from: Route.fullPath })

  const prompts = useQuery(promptsQuery(repoId, at))
  const path = search.path ?? prompts.data?.prompts[0]?.path
  const versions = useQuery(versionsQuery(repoId, at, path))
  const list = versions.data?.versions ?? []
  const selected = search.rev ? list.find((v) => v.rev === search.rev) : list[0]
  const right = search.right ?? (selected?.kind === 'deleted' ? undefined : selected?.rev)
  const left = search.left ?? olderCommit(list, right)

  const goTo = (offset: number) => {
    const index = list.findIndex((v) => v.rev === selected?.rev)
    const next = list[index + offset]
    if (index >= 0 && next) void navigate({ search: (prev) => ({ ...prev, rev: next.rev }) })
  }
  useNextPreviousKeys(
    () => goTo(1),
    () => goTo(-1),
  )

  // the URL's picks win over this render's defaults: two quick clicks must both land
  const pick = (side: Side, rev: string) =>
    void navigate({
      search: (prev) => ({
        ...prev,
        left: prev.left ?? left,
        right: prev.right ?? right,
        [side]: rev,
      }),
      replace: true,
    })

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto md:flex-row md:overflow-hidden">
      <nav
        aria-label="Prompts"
        className="max-h-72 flex-none overflow-y-auto border-b border-rule bg-surface py-2.5 md:max-h-none md:w-[220px] md:border-r md:border-b-0"
      >
        {prompts.isPending ? (
          <Loading what="prompts" />
        ) : prompts.isError ? (
          <LoadError what="prompts" error={prompts.error} />
        ) : (
          <PromptsPane repoId={repoId} list={prompts.data} selectedPath={path} />
        )}
      </nav>
      <section
        aria-label="Versions"
        className="max-h-80 flex-none overflow-y-auto border-b border-rule bg-surface py-2.5 md:max-h-none md:w-[270px] md:border-r md:border-b-0"
      >
        {path === undefined ? (
          prompts.isSuccess && <p className="px-3.5 text-muted">No prompt selected.</p>
        ) : versions.isPending ? (
          <Loading what="versions" />
        ) : versions.isError ? (
          <LoadError what="versions" error={versions.error} />
        ) : (
          <VersionsPane
            repoId={repoId}
            list={versions.data}
            selectedRev={selected?.rev}
            left={left}
            right={right}
            onPick={pick}
          />
        )}
      </section>
      <section aria-label="Version" className="min-w-0 flex-1 overflow-y-auto px-4.5 py-3.5">
        {path !== undefined && versions.isSuccess && (
          <VersionContent repoId={repoId} at={at} path={path} version={selected} rev={search.rev} />
        )}
      </section>
    </div>
  )
}

function VersionContent({
  repoId,
  at,
  path,
  version,
  rev,
}: {
  repoId: string
  at: string
  path: string
  version: Version | undefined
  rev: string | undefined
}) {
  const readable = version !== undefined && version.kind !== 'deleted'
  const content = useQuery({
    ...contentQuery(repoId, at, path, version?.rev ?? ''),
    enabled: readable,
  })
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap items-center gap-2.5">
        <h1 className="mono m-0 text-[15px] font-semibold break-all">{path}</h1>
        {version?.kind === 'worktree' && <WorktreeBadge />}
        {version?.kind === 'deleted' && <WorktreeBadge>deleted in working copy</WorktreeBadge>}
      </div>
      {version === undefined ? (
        <p role="alert" className="text-del-text">
          {rev ? `Version ${rev} is not in this prompt’s history at this snapshot.` : 'This prompt has no versions.'}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-ink-2">
            <span className="mono">
              {versionLabel(version)} · {versionSha(version)}
            </span>
            {version.author && <span>{version.author}</span>}
            {version.date && <time dateTime={version.date}>{version.date.slice(0, 10)}</time>}
            {version.marks.map((mark) => (
              <MarkChip key={mark.tag} mark={mark} versionLabel={versionLabel(version)} />
            ))}
            <span className="text-rule-strong">|</span>
            <TokenEstimate tokens={content.data?.tokens ?? version.tokens} />
            {content.data?.variables && (
              <>
                <span className="text-rule-strong">|</span>
                <VariableChips variables={content.data.variables} />
              </>
            )}
          </div>
          {version.kind === 'deleted' ? (
            <p className="text-ink-2">This prompt is deleted in the working copy.</p>
          ) : content.isPending ? (
            <p className="text-muted">Loading the text…</p>
          ) : content.isError ? (
            <ContentError error={content.error} />
          ) : (
            <PromptText content={content.data} />
          )}
        </>
      )}
      <p className="text-[11px] text-muted">J / K next / previous version · L / R pick the compare sides</p>
    </div>
  )
}
