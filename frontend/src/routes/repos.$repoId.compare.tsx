import { type UseQueryResult, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import { type ReactNode, useMemo, useRef } from 'react'
import type { Diff, PromptSummary, Version } from '@/client/types.gen'
import { DiffNotices, DiffSummaryLine } from '@/components/DiffSummary'
import { AssistPanel } from '@/components/AssistPanel'
import { DiffView, lineId } from '@/components/DiffView'
import { BaseProblems } from '@/components/DraftEditor'
import { LoadError, Loading, MarkChip, Notice, WorktreeBadge } from '@/components/ui'
import { revealQuote } from '@/lib/assist'
import { baseOf, describeBase, useDraftBase, useRewriteToDraft } from '@/lib/draftBase'
import {
  DRAFT,
  DRAFT_ELSEWHERE,
  DRAFT_LABEL,
  draftKey,
  useDraft,
  withBaseNewlines,
} from '@/lib/drafts'
import { relativeAge, versionLabel, versionSha } from '@/lib/format'
import { fullSymbol, groupPrompts, isUncertain, versionByRev } from '@/lib/prompts'
import { type DiffSides, WORKTREE, diffQuery, draftDiffQuery, promptsQuery, versionsQuery } from '@/lib/queries'
import { type DiffLayout, diffLayout, fullFlag, optionalString } from '@/lib/search'
import { useSnapshot } from '@/lib/snapshot'

/** `left_path` / `right_path` hold prompt ids (design §18.4), as the API's `*_path` params do. */
type CompareSearch = {
  left_path?: string
  left_rev?: string
  right_path?: string
  right_rev?: string
  view: DiffLayout
  full: 0 | 1
}

/**
 * Compare two versions — of one prompt or of two (design §9): summary line, side-by-side or
 * unified, whole file on `full=1`. Both sides and the layout live in the URL. A side may be the
 * prompt's draft (`rev=DRAFT`, design §21.4), its text read from this browser; at most one may.
 */
export const Route = createFileRoute('/repos/$repoId/compare')({
  validateSearch: (search: Record<string, unknown>): CompareSearch => ({
    left_path: optionalString(search.left_path),
    left_rev: optionalString(search.left_rev),
    right_path: optionalString(search.right_path),
    right_rev: optionalString(search.right_rev),
    view: diffLayout(search.view),
    full: fullFlag(search.full),
  }),
  component: ComparePage,
})

type SideName = 'left' | 'right'

function ComparePage() {
  const { repoId } = Route.useParams()
  const search = Route.useSearch()
  const { at } = useSnapshot()
  const { left_path, left_rev, right_path, right_rev } = search
  // two draft sides are refused in the right side's picker (§21.6); the page waits for a version
  const complete = left_path && left_rev && right_path && right_rev && !(left_rev === DRAFT && right_rev === DRAFT)
  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4.5 pb-6">
      <div className="flex flex-col gap-2.5 pt-3.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to="/repos/$repoId"
            params={{ repoId }}
            search={{ at, path: left_path, left: left_rev, right: right_rev }}
            className="text-ink-2 underline-offset-2 hover:underline"
          >
            ← Versions
          </Link>
          <h1 className="mono m-0 text-[15px] font-semibold break-all">
            {left_path === right_path || !right_path ? left_path : `${left_path} → ${right_path}`}
          </h1>
          {(left_rev === WORKTREE || right_rev === WORKTREE) && <WorktreeBadge />}
          <span className="flex-1" />
          <FullToggle />
          <LayoutToggle />
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <SidePicker side="left" path={left_path} rev={left_rev} otherRev={right_rev} />
          <SidePicker side="right" path={right_path} rev={right_rev} otherRev={left_rev} />
        </div>
        {!complete ? (
          <p className="text-ink-2">Pick a prompt and a version for both sides.</p>
        ) : left_rev === DRAFT || right_rev === DRAFT ? (
          <DraftCompare
            repoId={repoId}
            at={at}
            sides={{ leftPath: left_path, leftRev: left_rev, rightPath: right_path, rightRev: right_rev }}
            side={left_rev === DRAFT ? 'left' : 'right'}
            layout={search.view}
            full={search.full === 1}
          />
        ) : (
          <KnownCompare
            repoId={repoId}
            at={at}
            sides={{ leftPath: left_path, leftRev: left_rev, rightPath: right_path, rightRev: right_rev }}
            layout={search.view}
            full={search.full === 1}
          />
        )}
      </div>
    </div>
  )
}

function LayoutToggle() {
  const { view } = Route.useSearch()
  const options: { value: DiffLayout; label: string }[] = [
    { value: 'split', label: 'Side by side' },
    { value: 'unified', label: 'Unified' },
  ]
  return (
    <div role="group" aria-label="Diff layout" className="flex overflow-hidden rounded border border-rule-strong">
      {options.map((option, i) => (
        <Link
          key={option.value}
          from={Route.fullPath}
          search={(prev) => ({ ...prev, view: option.value })}
          className={`px-2.5 py-1 ${i > 0 ? 'border-l border-rule-strong' : ''} ${
            view === option.value ? 'bg-select text-ink' : 'bg-raised text-ink-2 hover:bg-hover'
          }`}
        >
          {option.label}
        </Link>
      ))}
    </div>
  )
}

/** A real toggle button (Space and Enter); its state lives in the URL (`full`). */
function FullToggle() {
  const { full } = Route.useSearch()
  const navigate = useNavigate({ from: Route.fullPath })
  return (
    <button
      type="button"
      aria-pressed={full === 1}
      onClick={() => void navigate({ search: (prev) => ({ ...prev, full: full === 1 ? 0 : 1 }) })}
      className={`rounded border border-rule-strong px-2.5 py-1 ${
        full === 1 ? 'bg-select text-ink' : 'bg-raised text-ink-2 hover:bg-hover'
      }`}
    >
      Show full file
    </button>
  )
}

const SIDE_COLOUR: Record<SideName, string> = { left: 'text-del-text', right: 'text-ins-text' }

/** A code prompt in a side picker: its symbol and line, and whether it is uncertain. */
function codeOptionLabel(prompt: PromptSummary): string {
  return [
    fullSymbol(prompt),
    prompt.line != null ? `L${prompt.line}` : undefined,
    isUncertain(prompt) ? 'uncertain' : undefined,
  ]
    .filter(Boolean)
    .join(' · ')
}

/**
 * Choose a prompt (by id) and one of its versions for one side; a new prompt starts at its newest
 * version. Prompt files are listed by path, code prompts by symbol under their file. The prompt's
 * draft in this browser is offered first, unless the other side is already a draft (§21.6).
 */
function SidePicker({
  side,
  path,
  rev,
  otherRev,
}: {
  side: SideName
  path?: string
  rev?: string
  otherRev?: string
}) {
  const { repoId } = Route.useParams()
  const { repo, at } = useSnapshot()
  const [draft] = useDraft(draftKey(repo, path ?? ''))
  const navigate = useNavigate({ from: Route.fullPath })
  const queryClient = useQueryClient()
  const prompts = useQuery(promptsQuery(repoId, at))
  const versions = useQuery(versionsQuery(repoId, at, path))
  const pathKey = side === 'left' ? 'left_path' : 'right_path'
  const revKey = side === 'left' ? 'left_rev' : 'right_rev'

  const choosePath = async (next: string) => {
    let newest: string | undefined
    try {
      const list = await queryClient.fetchQuery(versionsQuery(repoId, at, next))
      newest = list.versions.find((v) => v.kind !== 'deleted')?.rev
    } catch {
      newest = undefined // the version select shows the error
    }
    void navigate({ search: (prev) => ({ ...prev, [pathKey]: next, [revKey]: newest }) })
  }
  const chooseRev = (next: string) =>
    void navigate({ search: (prev) => ({ ...prev, [revKey]: next }) })

  const label = side === 'left' ? 'Left' : 'Right'
  const promptOptions: PromptSummary[] = prompts.data?.prompts ?? []
  const known = path === undefined || promptOptions.some((p) => p.id === path)
  const versionList = versions.data?.versions ?? []
  return (
    <fieldset className="flex flex-wrap items-center gap-1.5">
      <legend className={`float-left mr-1 font-semibold ${SIDE_COLOUR[side]}`}>{label}</legend>
      <select
        aria-label={`${label} prompt`}
        value={path ?? ''}
        disabled={!prompts.isSuccess}
        onChange={(e) => void choosePath(e.target.value)}
        className="mono max-w-[22rem] rounded border border-rule-strong bg-raised px-1.5 py-0.5"
      >
        {path === undefined && <option value="">choose a prompt…</option>}
        {!known && <option value={path}>{path}</option>}
        {groupPrompts(promptOptions).map((group) =>
          group.kind === 'file' ? (
            <option key={group.prompt.id} value={group.prompt.id}>
              {group.prompt.path}
            </option>
          ) : (
            <optgroup key={`code:${group.path}`} label={group.path}>
              {group.prompts.map((p) => (
                <option key={p.id} value={p.id}>
                  {codeOptionLabel(p)}
                </option>
              ))}
            </optgroup>
          ),
        )}
      </select>
      <select
        aria-label={`${label} version`}
        value={rev ?? ''}
        disabled={!versions.isSuccess}
        onChange={(e) => chooseRev(e.target.value)}
        className="mono rounded border border-rule-strong bg-raised px-1.5 py-0.5"
      >
        {rev === undefined && <option value="">choose a version…</option>}
        {(draft || rev === DRAFT) && (
          <option value={DRAFT} disabled={otherRev === DRAFT && rev !== DRAFT}>
            {DRAFT_LABEL} · {draft ? describeBase(draft.base, versions.data?.versions) : 'not in this browser'}
          </option>
        )}
        {versionList
          .filter((v) => v.kind !== 'deleted')
          .map((v) => (
            <option key={v.rev} value={v.rev}>
              {versionLabel(v)} · {versionSha(v)}
              {v.subject ? ` · ${v.subject}` : ''}
            </option>
          ))}
      </select>
      {versions.isError && <span className="text-del-text">versions unavailable</span>}
      {side === 'right' && rev === DRAFT && otherRev === DRAFT && (
        <span role="alert" className="text-del-text">
          Only one side of a compare can be a draft; pick a version for the other side.
        </span>
      )}
    </fieldset>
  )
}

function SideHeader({ version }: { version: Version | undefined }) {
  if (!version) return null
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span>
        {versionLabel(version)} · {versionSha(version)}
        {version.kind === 'commit' && version.date ? ` · ${relativeAge(version.date)} ago` : ''}
      </span>
      {version.marks.map((mark) => (
        <MarkChip key={mark.tag} mark={mark} versionLabel={versionLabel(version)} />
      ))}
    </span>
  )
}

type CompareProps = {
  repoId: string
  at: string
  sides: DiffSides
  layout: DiffLayout
  full: boolean
}

/** Scrolls to the first line of `diff` on screen (inside `shown`) that holds an answer's quote. */
function useDiffQuote(diff: Diff | undefined) {
  const shown = useRef<HTMLDivElement>(null)
  const showQuote = (quote: string): boolean => {
    const lines = diff?.hunks.flatMap((hunk) => hunk.lines) ?? []
    return revealQuote(
      lines.map((l) => l.text),
      quote,
      (i) => {
        const line = lines[i]
        return line && shown.current?.querySelector(`[data-line="${lineId(line)}"]`)
      },
    )
  }
  return { shown, showQuote }
}

/**
 * Two known versions (`GET /diff`), with the assistant's "Review this change" beside them (design
 * §20.7). An answer's quote is looked for in the diff's lines on screen (a collapsed region is not);
 * its rewrite improves the right side, so Use as draft fills that prompt's draft (§21.6).
 */
function KnownCompare({ repoId, at, sides, layout, full }: CompareProps) {
  const diff = useQuery(diffQuery(repoId, at, sides, full))
  const leftVersions = useQuery(versionsQuery(repoId, at, sides.leftPath))
  const rightVersions = useQuery(versionsQuery(repoId, at, sides.rightPath))
  const leftVersion = versionByRev(leftVersions.data?.versions, sides.leftRev)
  const rightVersion = versionByRev(rightVersions.data?.versions, sides.rightRev)
  const { shown, showQuote } = useDiffQuote(diff.data)
  const toDraft = useRewriteToDraft(repoId, at)
  // Use as draft fills the right side's prompt's draft, on that version (design §21.6)
  const base = rightVersion && baseOf(sides.rightPath, rightVersion)
  return (
    <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
      <div ref={shown} className="flex min-w-0 flex-1 flex-col gap-2.5">
        <CompareView
          diff={diff}
          left={leftVersion}
          right={rightVersion}
          headers={{ left: <SideHeader version={leftVersion} />, right: <SideHeader version={rightVersion} /> }}
          layout={layout}
          full={full}
        />
      </div>
      <AssistPanel
        repoId={repoId}
        at={at}
        review={{
          left: { path: sides.leftPath, rev: sides.leftRev },
          right: { path: sides.rightPath, rev: sides.rightRev },
        }}
        onQuote={showQuote}
        onUseAsDraft={base && toDraft(sides.rightPath, base)}
      />
    </div>
  )
}

/**
 * A known version and the draft on `side` (`POST /draft/diff`): the draft is read from this
 * browser, the only one that has it, and sent in its base's newline style, as the editor sends it.
 * A base that cannot be read leaves that style unknown: the page says why and asks for nothing.
 * The assistant reviews the same two sides; Use as draft fills the right side's draft — the draft
 * itself, or the right version's prompt's draft on that version (design §21.6).
 */
function DraftCompare({ repoId, at, sides, side, layout, full }: CompareProps & { side: SideName }) {
  const { repo } = useSnapshot()
  const path = side === 'left' ? sides.leftPath : sides.rightPath
  const known = side === 'left' ? { path: sides.rightPath, rev: sides.rightRev } : { path: sides.leftPath, rev: sides.leftRev }
  const [draft] = useDraft(draftKey(repo, path))
  const base = useDraftBase(repoId, at, draft?.base ?? null)
  const text = useMemo(() => withBaseNewlines(draft?.text ?? '', base.baseText), [draft, base.baseText])
  const ready = draft !== null && (draft.base === null || base.baseText !== null)
  const diff = useQuery(draftDiffQuery(repoId, at, ready ? known : undefined, { side, path, text }, full))
  const versions = useQuery(versionsQuery(repoId, at, known.path))
  const version = versionByRev(versions.data?.versions, known.rev)
  const { shown, showQuote } = useDiffQuote(diff.data)
  const toDraft = useRewriteToDraft(repoId, at)
  if (!draft) return <Notice tone="warn">{DRAFT_ELSEWHERE}</Notice>

  const draftHeader = (
    <span data-testid="draft-side-header">
      {DRAFT_LABEL} · {describeBase(draft.base, base.versions)}
    </span>
  )
  const knownHeader = <SideHeader version={version} />
  const drafted = { path, text }
  // Use as draft fills the right side's draft (design §21.6): this draft when it is on the right, else
  // the right version's prompt's draft, on that version
  const useAsDraft =
    side === 'right' ? toDraft(path) : version && toDraft(known.path, baseOf(known.path, version))
  return (
    <>
      <Notice tone="warn">
        <span>Draft — only in this browser, not in git</span>
        <Link
          to="/repos/$repoId/draft"
          params={{ repoId }}
          search={{ at, path }}
          className="underline underline-offset-2"
        >
          Edit draft
        </Link>
      </Notice>
      {base.broken ? (
        <BaseProblems base={base} />
      ) : (
        <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
          <div ref={shown} className="flex min-w-0 flex-1 flex-col gap-2.5">
            <CompareView
              diff={diff}
              left={side === 'left' ? undefined : version}
              right={side === 'right' ? undefined : version}
              headers={
                side === 'left' ? { left: draftHeader, right: knownHeader } : { left: knownHeader, right: draftHeader }
              }
              layout={layout}
              full={full}
            />
          </div>
          {ready && (
            <AssistPanel
              repoId={repoId}
              at={at}
              review={side === 'left' ? { left: drafted, right: known } : { left: known, right: drafted }}
              onQuote={showQuote}
              onUseAsDraft={useAsDraft}
            />
          )}
        </div>
      )}
    </>
  )
}

function CompareView({
  diff,
  left,
  right,
  headers,
  layout,
  full,
}: {
  diff: UseQueryResult<Diff>
  left: Version | undefined
  right: Version | undefined
  headers: { left: ReactNode; right: ReactNode }
  layout: DiffLayout
  full: boolean
}) {
  if (diff.isPending) return <Loading what="the diff" />
  if (diff.isError) return <LoadError what="the diff" error={diff.error} />
  return (
    <>
      <DiffSummaryLine diff={diff.data} left={left} right={right} />
      <DiffNotices diff={diff.data} />
      <DiffView
        diff={diff.data}
        layout={layout}
        headers={headers}
        expand={
          full ? undefined : (
            <Link
              from={Route.fullPath}
              search={(prev) => ({ ...prev, full: 1 as const })}
              className="text-ink-2 underline underline-offset-2"
            >
              show full file
            </Link>
          )
        }
      />
      <p className="text-[11px] text-muted">
        Whitespace-only lines are dimmed; tabs and trailing spaces are marked.
      </p>
    </>
  )
}
