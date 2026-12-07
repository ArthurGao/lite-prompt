import { Link, useNavigate } from '@tanstack/react-router'
import { type ReactNode, useMemo, useState } from 'react'
import type { PromptList, PromptSummary } from '@/client/types.gen'
import { type DraftEntry, newDraftPathError, useDrafts } from '@/lib/drafts'
import { relativeAge } from '@/lib/format'
import {
  confidenceLabel,
  fullSymbol,
  groupPrompts,
  isCode,
  isUncertain,
  matchesFilter,
  shortSymbol,
  splitPath,
} from '@/lib/prompts'
import { useSnapshot } from '@/lib/snapshot'
import { useSpot } from '@/lib/spotlight'
import { ConfidenceChip, DetectedLabel, LanguageBadge } from './CodePrompt'
import { BUTTON, Notice, PaneTitle } from './ui'

const ROW = 'block py-1 hover:bg-hover'
const SELECTED = 'bg-select font-medium shadow-[inset_2px_0_0_var(--focus)]'

/** On a prompt that has a draft in this browser (design §21.4). */
function DraftChip() {
  return (
    <span
      title="has a draft in this browser"
      className="rounded-[3px] bg-select px-1 text-[10px] font-semibold text-ink-2"
    >
      draft
    </span>
  )
}

/** A link that selects one prompt by its id; the other prompt's version picks are dropped. */
function PromptLink({
  repoId,
  prompt,
  selected,
  className,
  title,
  label,
  spot = '',
  children,
}: {
  repoId: string
  prompt: PromptSummary
  selected: boolean
  className: string
  title: string
  label?: string
  spot?: string
  children: ReactNode
}) {
  return (
    <Link
      to="/repos/$repoId"
      params={{ repoId }}
      search={(prev) => ({ at: prev.at, path: prompt.id, uncertain: prev.uncertain })}
      title={title}
      aria-label={label}
      aria-current={selected ? 'page' : undefined}
      data-detected={prompt.detected_by ?? undefined}
      className={`${ROW} ${className} ${selected ? SELECTED : ''} ${spot}`}
    >
      {children}
    </Link>
  )
}

function FileRow({
  repoId,
  prompt,
  selected,
  drafted,
}: {
  repoId: string
  prompt: PromptSummary
  selected: boolean
  drafted: boolean
}) {
  const { dir, base } = splitPath(prompt.path)
  return (
    <PromptLink repoId={repoId} prompt={prompt} selected={selected} className="px-3.5" title={prompt.path}>
      <span className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate">{base}</span>
        {drafted && <DraftChip />}
        {prompt.modified && (
          <span
            title="modified in working copy"
            className="rounded-[3px] bg-warn-wash px-1 text-[10px] font-semibold text-warn-text"
          >
            M
          </span>
        )}
        <span className="mono text-[11px] text-muted">{prompt.versions}v</span>
        <span className="w-6 text-right text-[11px] text-muted">{relativeAge(prompt.last_change)}</span>
      </span>
      {(dir || prompt.latest_mark) && (
        <span className="flex items-center gap-2 text-[11px] text-muted">
          <span className="min-w-0 flex-1 truncate">{dir}</span>
          {prompt.latest_mark && (
            <span className="rounded-[3px] border border-rule-strong px-1 text-ink-2">
              {prompt.latest_mark}
            </span>
          )}
        </span>
      )}
    </PromptLink>
  )
}

/** One code prompt: short symbol (full one in the title), `L<line>`, score and how it was found. */
function CodeRow({
  repoId,
  prompt,
  selected,
  spotted,
  drafted,
}: {
  repoId: string
  prompt: PromptSummary
  selected: boolean
  drafted: boolean
  /** This row is the one `hl=code` points at. */
  spotted: boolean
}) {
  const spot = useSpot('code', spotted)
  // the visible row is terse; a screen reader gets the same facts as words
  const label = [
    fullSymbol(prompt),
    prompt.line != null ? `line ${prompt.line}` : undefined,
    prompt.confidence != null ? `score ${confidenceLabel(prompt.confidence)}` : undefined,
    prompt.detected_by ?? undefined,
  ]
    .filter(Boolean)
    .join(', ')
  return (
    <PromptLink
      repoId={repoId}
      prompt={prompt}
      selected={selected}
      className={`pr-3.5 pl-6 ${isUncertain(prompt) ? 'opacity-70' : ''}`}
      title={fullSymbol(prompt)}
      label={label}
      spot={spot}
    >
      <span className="flex items-center gap-1.5">
        <span className="mono min-w-0 flex-1 truncate">{shortSymbol(prompt)}</span>
        {drafted && <DraftChip />}
        {prompt.line != null && <span className="mono text-[11px] text-muted">L{prompt.line}</span>}
        <ConfidenceChip confidence={prompt.confidence} />
        <DetectedLabel detectedBy={prompt.detected_by} />
      </span>
    </PromptLink>
  )
}

/**
 * "New draft": a path for a new prompt, checked here as the server would (and against the prompts
 * listed: an existing one is edited, not drafted anew), then its editor.
 */
function NewDraftForm({
  repoId,
  prompts,
  onClose,
}: {
  repoId: string
  prompts: PromptSummary[]
  onClose: () => void
}) {
  const navigate = useNavigate()
  const [path, setPath] = useState('')
  const [error, setError] = useState<string | null>(null)
  return (
    <form
      className="mx-3.5 mb-2 flex flex-col gap-1.5"
      onSubmit={(e) => {
        e.preventDefault()
        const problem =
          newDraftPathError(path) ??
          (prompts.some((p) => p.path === path) ? 'A prompt already lives at this path.' : null)
        setError(problem)
        if (problem === null) {
          void navigate({
            to: '/repos/$repoId/draft',
            params: { repoId },
            search: (prev: { at?: string }) => ({ at: prev.at, new: path }),
          })
        }
      }}
    >
      <label className="flex flex-col gap-1 text-muted">
        <span className="sr-only">New prompt path</span>
        <input
          type="text"
          value={path}
          onChange={(e) => setPath(e.target.value)}
          placeholder="prompts/new.txt"
          aria-invalid={error !== null}
          autoFocus
          className="mono w-full rounded border border-rule-strong bg-raised px-2 py-1 text-ink"
        />
      </label>
      {error && (
        <p role="alert" className="m-0 text-[11px] text-del-text">
          {error}
        </p>
      )}
      <span className="flex gap-1.5">
        <button type="submit" className={`${BUTTON} font-medium`}>
          Create
        </button>
        <button type="button" onClick={onClose} className="rounded px-2 py-0.5 text-ink-2 hover:bg-hover">
          Cancel
        </button>
      </span>
    </form>
  )
}

/** New-prompt drafts of this repo, each opening its editor. */
function DraftsGroup({ repoId, drafts }: { repoId: string; drafts: DraftEntry[] }) {
  return (
    <div className="mt-2">
      <PaneTitle>Drafts</PaneTitle>
      <ul aria-label="Drafts">
        {drafts.map(({ key, path }) => {
          const { dir, base } = splitPath(path)
          return (
            <li key={key}>
              <Link
                to="/repos/$repoId/draft"
                params={{ repoId }}
                search={(prev: { at?: string }) => ({ at: prev.at, new: path })}
                title={`${path} — draft, only in this browser`}
                className={`${ROW} px-3.5`}
              >
                <span className="block truncate">{base}</span>
                {dir && <span className="block truncate text-[11px] text-muted">{dir}</span>}
              </Link>
            </li>
          )
        })}
      </ul>
    </div>
  )
}

/**
 * The prompts at the snapshot: prompt files as rows, code prompts grouped under their source file
 * (design §18.5). Uncertain code prompts are hidden unless `showUncertain` (kept in the URL); the
 * selected one always stays visible. The filter matches path, symbol and id.
 */
export function PromptsPane({
  repoId,
  list,
  selectedId,
  showUncertain,
  onToggleUncertain,
}: {
  repoId: string
  list: PromptList
  selectedId: string | undefined
  showUncertain: boolean
  onToggleUncertain: () => void
}) {
  const [filter, setFilter] = useState('')
  const [creating, setCreating] = useState(false)
  const { repo } = useSnapshot()
  const drafts = useDrafts(repo)
  const drafted = useMemo(
    () => new Set(drafts.flatMap((d) => (d.promptId === null ? [] : [d.promptId]))),
    [drafts],
  )
  const newDrafts = drafts.filter((d) => d.promptId === null)
  const needle = filter.trim().toLowerCase()
  const listed = showUncertain ? list.prompts : list.prompts.filter((p) => !isUncertain(p))
  const uncertain = list.prompts.filter(isUncertain).length
  const inCode = listed.filter(isCode).length
  const groups = useMemo(
    () =>
      groupPrompts(
        list.prompts.filter(
          (p) =>
            (showUncertain || !isUncertain(p) || p.id === selectedId) && matchesFilter(p, needle),
        ),
      ),
    [list.prompts, showUncertain, selectedId, needle],
  )
  const uncertainSpot = useSpot('uncertain')
  const newDraftSpot = useSpot('newdraft')
  // `hl=code` points at the selected code prompt, else the first one listed
  const shownInCode = groups.flatMap((g) => (g.kind === 'code' ? g.prompts : []))
  const codeSpotId = (shownInCode.find((p) => p.id === selectedId) ?? shownInCode[0])?.id
  return (
    <>
      <PaneTitle>
        <span>
          Prompts · {listed.length}
          {inCode > 0 && ` (${inCode} in code)`}
        </span>
        <button
          type="button"
          aria-expanded={creating}
          onClick={() => setCreating((open) => !open)}
          className={`rounded border border-rule-strong bg-raised px-1.5 py-px text-[11px] font-medium tracking-normal text-ink normal-case hover:bg-hover ${newDraftSpot}`}
        >
          New draft
        </button>
      </PaneTitle>
      {creating && <NewDraftForm repoId={repoId} prompts={list.prompts} onClose={() => setCreating(false)} />}
      <label className="mx-3.5 mb-2 flex items-center gap-1.5 text-muted">
        <span className="sr-only">Filter prompts</span>
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="filter prompts…"
          className="w-full rounded border border-rule-strong bg-raised px-2 py-1 text-ink"
        />
      </label>
      {uncertain > 0 && (
        <button
          type="button"
          aria-pressed={showUncertain}
          onClick={onToggleUncertain}
          className={`mx-3.5 mb-2 rounded border px-2 py-0.5 text-[11px] ${
            showUncertain
              ? 'border-warn-mark/60 bg-warn-wash text-warn-text'
              : 'border-rule-strong bg-raised text-ink-2 hover:bg-hover'
          } ${uncertainSpot}`}
        >
          Show uncertain ({uncertain})
        </button>
      )}
      {list.config_error && (
        <Notice tone="warn" className="mx-3.5 mb-2 text-[11px]">
          Repo config ignored: {list.config_error}
        </Notice>
      )}
      {list.prompts.length === 0 ? (
        <p className="px-3.5 py-2 text-ink-2">
          No prompt files at this snapshot (config: {list.config_source}).
        </p>
      ) : groups.length === 0 ? (
        <p className="px-3.5 py-2 text-muted">No prompt matches “{filter}”.</p>
      ) : (
        <ul>
          {groups.map((group) => {
            if (group.kind === 'file') {
              const { prompt } = group
              return (
                <li key={prompt.id}>
                  <FileRow
                    repoId={repoId}
                    prompt={prompt}
                    selected={prompt.id === selectedId}
                    drafted={drafted.has(prompt.id)}
                  />
                </li>
              )
            }
            const { dir, base } = splitPath(group.path)
            return (
              <li key={`code:${group.path}`} className="mt-1">
                <div
                  data-testid={`group ${group.path}`}
                  title={group.path}
                  className="px-3.5 pt-1 text-ink-2"
                >
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate">{base}</span>
                    <LanguageBadge language={group.language} />
                  </span>
                  {dir && <span className="block truncate text-[11px] text-muted">{dir}</span>}
                </div>
                <ul aria-label={`Prompts in ${group.path}`}>
                  {group.prompts.map((prompt) => (
                    <li key={prompt.id}>
                      <CodeRow
                        repoId={repoId}
                        prompt={prompt}
                        selected={prompt.id === selectedId}
                        spotted={prompt.id === codeSpotId}
                        drafted={drafted.has(prompt.id)}
                      />
                    </li>
                  ))}
                </ul>
              </li>
            )
          })}
        </ul>
      )}
      {newDrafts.length > 0 && <DraftsGroup repoId={repoId} drafts={newDrafts} />}
    </>
  )
}
