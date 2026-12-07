import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, createFileRoute, useNavigate } from '@tanstack/react-router'
import type { PromptSummary, Version } from '@/client/types.gen'
import { DiffNotices, DiffSummaryLine } from '@/components/DiffSummary'
import { DiffView } from '@/components/DiffView'
import { LoadError, Loading, MarkChip, WorktreeBadge } from '@/components/ui'
import { relativeAge, versionLabel, versionSha } from '@/lib/format'
import { fullSymbol, groupPrompts, isUncertain } from '@/lib/prompts'
import { WORKTREE, diffQuery, promptsQuery, versionsQuery } from '@/lib/queries'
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
 * unified, whole file on `full=1`. Both sides and the layout live in the URL.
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
  const complete = left_path && left_rev && right_path && right_rev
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
          <SidePicker side="left" path={left_path} rev={left_rev} />
          <SidePicker side="right" path={right_path} rev={right_rev} />
        </div>
        {complete ? (
          <CompareBody
            repoId={repoId}
            at={at}
            sides={{ leftPath: left_path, leftRev: left_rev, rightPath: right_path, rightRev: right_rev }}
            layout={search.view}
            full={search.full === 1}
          />
        ) : (
          <p className="text-ink-2">Pick a prompt and a version for both sides.</p>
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
 * version. Prompt files are listed by path, code prompts by symbol under their file.
 */
function SidePicker({ side, path, rev }: { side: SideName; path?: string; rev?: string }) {
  const { repoId } = Route.useParams()
  const { at } = useSnapshot()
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
        {(versions.data?.versions ?? [])
          .filter((v) => v.kind !== 'deleted')
          .map((v) => (
            <option key={v.rev} value={v.rev}>
              {versionLabel(v)} · {versionSha(v)}
              {v.subject ? ` · ${v.subject}` : ''}
            </option>
          ))}
      </select>
      {versions.isError && <span className="text-del-text">versions unavailable</span>}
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

function CompareBody({
  repoId,
  at,
  sides,
  layout,
  full,
}: {
  repoId: string
  at: string
  sides: { leftPath: string; leftRev: string; rightPath: string; rightRev: string }
  layout: DiffLayout
  full: boolean
}) {
  const diff = useQuery(diffQuery(repoId, at, sides, full))
  const leftVersions = useQuery(versionsQuery(repoId, at, sides.leftPath))
  const rightVersions = useQuery(versionsQuery(repoId, at, sides.rightPath))
  const leftVersion = leftVersions.data?.versions.find((v) => v.rev === sides.leftRev)
  const rightVersion = rightVersions.data?.versions.find((v) => v.rev === sides.rightRev)

  if (diff.isPending) return <Loading what="the diff" />
  if (diff.isError) return <LoadError what="the diff" error={diff.error} />
  return (
    <>
      <DiffSummaryLine diff={diff.data} left={leftVersion} right={rightVersion} />
      <DiffNotices diff={diff.data} />
      <DiffView
        diff={diff.data}
        layout={layout}
        headers={{ left: <SideHeader version={leftVersion} />, right: <SideHeader version={rightVersion} /> }}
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
