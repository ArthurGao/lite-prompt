import { useQuery } from '@tanstack/react-query'
import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { type ReactNode, useState } from 'react'
import type { RepoDetail } from '@/client/types.gen'
import { DraftEditor } from '@/components/DraftEditor'
import { LoadError, Loading, Notice } from '@/components/ui'
import { describeBase } from '@/lib/draftBase'
import { type Draft, type DraftBase, draftKey, loadDraft, newDraftKey, newDraftPathError } from '@/lib/drafts'
import { fullSymbol, isCode, versionByRev } from '@/lib/prompts'
import { WORKTREE, contentQuery, promptsQuery, versionsQuery } from '@/lib/queries'
import { optionalString } from '@/lib/search'
import { useSnapshot } from '@/lib/snapshot'

/** `path` is the prompt id of an edit draft, `new` the path of a new prompt's draft; `base_rev`
 * names the version an edit starts from when the prompt has no draft yet (newest otherwise). */
type DraftSearch = { path?: string; new?: string; base_rev?: string }

/** One draft in its editor (design §21.4). Drafts live only in this browser (§21.2). */
export const Route = createFileRoute('/repos/$repoId/draft')({
  validateSearch: (search: Record<string, unknown>): DraftSearch => ({
    path: optionalString(search.path),
    new: optionalString(search.new),
    base_rev: optionalString(search.base_rev),
  }),
  component: DraftPage,
})

function fresh(text: string, base: DraftBase | null): Draft {
  const now = new Date().toISOString()
  return { text, base, created: now, updated: now }
}

function DraftPage() {
  const { repoId } = Route.useParams()
  const search = Route.useSearch()
  const { repo, at } = useSnapshot()
  if (search.new !== undefined) {
    const error = newDraftPathError(search.new)
    return (
      <Page repoId={repoId} at={at} title={search.new} base={null}>
        {error ? (
          <p role="alert" className="text-del-text">
            {error}
          </p>
        ) : (
          <NewDraft key={newDraftKey(repo, search.new)} repoId={repoId} at={at} repo={repo} path={search.new} />
        )}
      </Page>
    )
  }
  if (search.path === undefined) {
    return (
      <Page repoId={repoId} at={at} title="Draft" base={null}>
        <p className="text-ink-2">Open a prompt and press Edit, or start a New draft in the prompts pane.</p>
      </Page>
    )
  }
  return (
    <EditDraft
      key={draftKey(repo, search.path)}
      repoId={repoId}
      at={at}
      repo={repo}
      id={search.path}
      baseRev={search.base_rev}
    />
  )
}

/** The page around an editor: back to the prompt, its name and what the draft is based on. */
function Page({
  repoId,
  at,
  title,
  base,
  backTo,
  children,
}: {
  repoId: string
  at: string
  title: string
  base: DraftBase | null | undefined
  backTo?: string
  children: ReactNode
}) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4.5 pb-6">
      <div className="flex flex-col gap-2.5 pt-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to="/repos/$repoId"
            params={{ repoId }}
            search={{ at, path: backTo }}
            className="text-ink-2 underline-offset-2 hover:underline"
          >
            ← Versions
          </Link>
          <h1 className="mono m-0 text-[15px] font-semibold break-all">{title}</h1>
          <span className="rounded-[3px] bg-select px-1.5 py-px text-[11px] text-ink-2">draft</span>
          {base !== undefined && <span className="mono text-ink-2">{describeBase(base)}</span>}
        </div>
        {children}
      </div>
    </div>
  )
}

function NewDraft({ repoId, at, repo, path }: { repoId: string; at: string; repo: RepoDetail; path: string }) {
  const navigate = useNavigate()
  const key = newDraftKey(repo, path)
  const [existing] = useState(() => loadDraft(key))
  const [initial] = useState(() => existing ?? fresh('', null))
  return (
    <DraftEditor
      repoId={repoId}
      at={at}
      storageKey={key}
      initial={initial}
      create={existing === null}
      label={path}
      code={false}
      onDiscarded={() => void navigate({ to: '/repos/$repoId', params: { repoId }, search: { at } })}
    />
  )
}

/**
 * An edit of a prompt: its draft when it has one; otherwise a new draft from `baseRev` (or the
 * newest version), whose text and base are saved as the editor opens.
 */
function EditDraft({
  repoId,
  at,
  repo,
  id,
  baseRev,
}: {
  repoId: string
  at: string
  repo: RepoDetail
  id: string
  baseRev: string | undefined
}) {
  const navigate = useNavigate()
  const key = draftKey(repo, id)
  const [existing] = useState(() => loadDraft(key))
  // the draft the editor opened on, latched: once it exists, no refetch of the versions or of the
  // working copy may replace or unmount it (the WORKTREE row drops when the file is committed)
  const [initial, setInitial] = useState<Draft | null>(existing)
  const prompt = useQuery(promptsQuery(repoId, at)).data?.prompts.find((p) => p.id === id)
  const versions = useQuery({ ...versionsQuery(repoId, at, id), enabled: initial === null })
  const list = versions.data?.versions ?? []
  const version = baseRev ? versionByRev(list, baseRev) : list.find((v) => v.kind !== 'deleted')
  const editable = version !== undefined && version.kind !== 'deleted'
  const content = useQuery({
    ...contentQuery(repoId, at, id, version?.rev ?? ''),
    enabled: editable && initial === null,
  })
  const text = content.data?.text
  if (initial === null && version !== undefined && text !== undefined) {
    // set while rendering (React's "adjusting state when a prop changes"): no extra commit
    setInitial(fresh(text, { path: id, rev: version.rev, number: version.number }))
  }
  const title = prompt && isCode(prompt) ? fullSymbol(prompt) : id

  let body: ReactNode
  if (initial) {
    // one draft per prompt (§21.2): Edit on another version opens it as it is, and says so
    const other =
      existing?.base && baseRev !== undefined && existing.base.rev !== baseRev ? existing.base : null
    body = (
      <>
        {other && (
          <Notice tone="info">
            {other.rev === WORKTREE
              ? 'This draft is based on the working copy'
              : `This draft is based on v${other.number ?? '?'}`}
          </Notice>
        )}
        <DraftEditor
          repoId={repoId}
          at={at}
          storageKey={key}
          initial={initial}
          create={existing === null}
          label={id}
          code={prompt ? isCode(prompt) : id.includes('#')}
          onDiscarded={() =>
            void navigate({ to: '/repos/$repoId', params: { repoId }, search: { at, path: id } })
          }
        />
      </>
    )
  } else if (versions.isError) {
    body = <LoadError what="the versions" error={versions.error} />
  } else if (content.isError) {
    body = <LoadError what="the text" error={content.error} />
  } else if (versions.isSuccess && !editable) {
    body = (
      <Notice tone="error">
        {baseRev ? `Version ${baseRev} cannot be edited at this snapshot.` : 'This prompt has no version to edit.'}
      </Notice>
    )
  } else {
    body = <Loading what="the text" />
  }
  return (
    <Page repoId={repoId} at={at} title={title} base={initial?.base} backTo={id}>
      {body}
    </Page>
  )
}
