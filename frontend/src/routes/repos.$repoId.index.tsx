import { useQuery } from '@tanstack/react-query'
import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { useRef } from 'react'
import type { PromptSummary, Version } from '@/client/types.gen'
import { AssistPanel } from '@/components/AssistPanel'
import { CodeAround, ConfidenceChip, DetectedLabel, LanguageBadge, ReasonChips } from '@/components/CodePrompt'
import { ContentError, PromptText, textLines } from '@/components/PromptText'
import { PromptsPane } from '@/components/PromptsPane'
import { TokenEstimate } from '@/components/TokenEstimate'
import { VariableChips } from '@/components/VariableChips'
import { type Side, VersionsPane } from '@/components/VersionsPane'
import { FirstVisitHint } from '@/components/FirstVisitHint'
import { LoadError, Loading, MarkChip, WorktreeBadge } from '@/components/ui'
import { revealQuote } from '@/lib/assist'
import { baseOf, useRewriteToDraft } from '@/lib/draftBase'
import { pickSide } from '@/lib/drafts'
import { versionLabel, versionSha } from '@/lib/format'
import { useFirstVisitHint } from '@/lib/hint'
import { useNextPreviousKeys } from '@/lib/keys'
import { contentQuery, promptsQuery, versionsQuery } from '@/lib/queries'
import { fullSymbol, isCode, isUncertain } from '@/lib/prompts'
import { optionalString, uncertainFlag } from '@/lib/search'
import { useSnapshot } from '@/lib/snapshot'
import {
  type Spot,
  SpotlightContext,
  prefersReducedMotion,
  spotParam,
  spotClass,
  useSpot,
  useSpotlight,
} from '@/lib/spotlight'

/** `path` holds the prompt's id (design §18.4); `uncertain=1` lists uncertain code prompts; `hl`
 * names a control to highlight (the guide's "Show me" links, lib/spotlight.ts). */
type RepoPageSearch = {
  path?: string
  rev?: string
  left?: string
  right?: string
  uncertain?: 1
  hl?: Spot
}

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
    uncertain: uncertainFlag(search.uncertain),
    hl: spotParam(search.hl),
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
  const showUncertain = search.uncertain === 1
  const promptList = prompts.data?.prompts ?? []
  const id = search.path ?? promptList.find((p) => showUncertain || !isUncertain(p))?.id
  const prompt = promptList.find((p) => p.id === id)
  const versions = useQuery(versionsQuery(repoId, at, id))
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
      search: (prev) => pickSide({ ...prev, left: prev.left ?? left, right: prev.right ?? right }, side, rev),
      replace: true,
    })

  const [hint, dismissHint] = useFirstVisitHint()
  const spotlight = {
    spot: useSpotlight(search.hl),
    flash: hint ? ('lr' as const) : undefined,
    motion: !prefersReducedMotion(),
  }
  const promptsSpot = spotClass('prompts', spotlight)
  const versionsSpot = spotClass('versions', spotlight)

  return (
    <SpotlightContext.Provider value={spotlight}>
      <div className="flex min-h-0 flex-1 flex-col overflow-auto md:flex-row md:overflow-hidden">
        <nav
          aria-label="Prompts"
          className={`max-h-72 flex-none overflow-y-auto border-b border-rule bg-surface py-2.5 md:max-h-none md:w-[220px] md:border-r md:border-b-0 ${promptsSpot}`}
        >
          {prompts.isPending ? (
            <Loading what="prompts" />
          ) : prompts.isError ? (
            <LoadError what="prompts" error={prompts.error} />
          ) : (
            <PromptsPane
              repoId={repoId}
              list={prompts.data}
              selectedId={id}
              showUncertain={showUncertain}
              onToggleUncertain={() =>
                void navigate({
                  search: (prev) => ({ ...prev, uncertain: showUncertain ? undefined : (1 as const) }),
                  replace: true,
                })
              }
            />
          )}
        </nav>
        <section
          aria-label="Versions"
          className={`max-h-80 flex-none overflow-y-auto border-b border-rule bg-surface py-2.5 md:max-h-none md:w-[270px] md:border-r md:border-b-0 ${versionsSpot}`}
        >
          {hint && <FirstVisitHint onDismiss={dismissHint} />}
          {id === undefined ? (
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
          {id !== undefined && versions.isSuccess && (
            <VersionContent
              repoId={repoId}
              at={at}
              id={id}
              prompt={prompt}
              version={selected}
              rev={search.rev}
            />
          )}
        </section>
      </div>
    </SpotlightContext.Provider>
  )
}

/**
 * Where a code prompt is (design §18.5): language, `path:line` at the shown version (the code
 * context's line when it has one), score, how it was found, and the reasons behind it.
 */
function CodePlace({ prompt, path, line }: { prompt: PromptSummary; path: string; line: number | null }) {
  return (
    <>
      <div data-testid="code-place" className="flex flex-wrap items-center gap-2">
        <LanguageBadge language={prompt.language} />
        <span className="mono text-ink-2 break-all">
          {path}
          {line != null && `:${line}`}
        </span>
        <ConfidenceChip confidence={prompt.confidence} />
        <DetectedLabel detectedBy={prompt.detected_by} />
      </div>
      <ReasonChips reasons={prompt.reasons ?? []} />
    </>
  )
}

/**
 * One version: its text, tokens and variables, and the assistant's "Suggest improvements" beside it
 * (design §20.7); an answer's quote is looked for in the text's lines, and its rewrite can become
 * this prompt's draft on this version (§21.6).
 */
function VersionContent({
  repoId,
  at,
  id,
  prompt,
  version,
  rev,
}: {
  repoId: string
  at: string
  id: string
  prompt: PromptSummary | undefined
  version: Version | undefined
  rev: string | undefined
}) {
  const readable = version !== undefined && version.kind !== 'deleted'
  const content = useQuery({
    ...contentQuery(repoId, at, id, version?.rev ?? ''),
    enabled: readable,
  })
  const code = prompt !== undefined && isCode(prompt) ? prompt : undefined
  const title = code ? fullSymbol(code) : id
  const context = content.data?.code_context ?? null
  const text = useRef<HTMLDivElement>(null)
  const toDraft = useRewriteToDraft(repoId, at)
  const editSpot = useSpot('edit')
  const showQuote = (quote: string): boolean => {
    return revealQuote(content.data ? textLines(content.data.text) : [], quote, (i) =>
      text.current?.querySelectorAll('li')[i],
    )
  }
  return (
    <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-2.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="mono m-0 text-[15px] font-semibold break-all">{title}</h1>
          {version?.kind === 'worktree' && <WorktreeBadge />}
          {version?.kind === 'deleted' && <WorktreeBadge>deleted in working copy</WorktreeBadge>}
          {readable && content.isSuccess && (
            <Link
              to="/repos/$repoId/draft"
              params={{ repoId }}
              search={{ at, path: id, base_rev: version.rev }}
              title="Edit as a draft kept only in this browser"
              className={`ml-auto rounded border border-rule-strong bg-raised px-2 py-0.5 font-medium text-ink hover:bg-hover ${editSpot}`}
            >
              Edit
            </Link>
          )}
        </div>
        {code && (
          <CodePlace
            prompt={code}
            path={version?.path ?? code.path}
            line={context?.string_first ?? code.line ?? null}
          />
        )}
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
              <>
                <div ref={text}>
                  <PromptText content={content.data} label={title} markPlaceholders={code !== undefined} />
                </div>
                {context && <CodeAround context={context} />}
              </>
            )}
          </>
        )}
        <p className="text-[11px] text-muted">J / K next / previous version · L / R pick the compare sides</p>
      </div>
      {readable && (
        <AssistPanel
          repoId={repoId}
          at={at}
          improve={{ path: id, rev: version.rev }}
          onQuote={showQuote}
          onUseAsDraft={toDraft(id, baseOf(id, version))}
        />
      )}
    </div>
  )
}
