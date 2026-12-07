import { Link } from '@tanstack/react-router'
import { type ReactNode, useMemo, useState } from 'react'
import type { PromptList, PromptSummary } from '@/client/types.gen'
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
import { useSpot } from '@/lib/spotlight'
import { ConfidenceChip, DetectedLabel, LanguageBadge } from './CodePrompt'
import { Notice, PaneTitle } from './ui'

const ROW = 'block py-1 hover:bg-hover'
const SELECTED = 'bg-select font-medium shadow-[inset_2px_0_0_var(--focus)]'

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

function FileRow({ repoId, prompt, selected }: { repoId: string; prompt: PromptSummary; selected: boolean }) {
  const { dir, base } = splitPath(prompt.path)
  return (
    <PromptLink repoId={repoId} prompt={prompt} selected={selected} className="px-3.5" title={prompt.path}>
      <span className="flex items-center gap-2">
        <span className="min-w-0 flex-1 truncate">{base}</span>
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
}: {
  repoId: string
  prompt: PromptSummary
  selected: boolean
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
        {prompt.line != null && <span className="mono text-[11px] text-muted">L{prompt.line}</span>}
        <ConfidenceChip confidence={prompt.confidence} />
        <DetectedLabel detectedBy={prompt.detected_by} />
      </span>
    </PromptLink>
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
      </PaneTitle>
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
                  <FileRow repoId={repoId} prompt={prompt} selected={prompt.id === selectedId} />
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
                      />
                    </li>
                  ))}
                </ul>
              </li>
            )
          })}
        </ul>
      )}
    </>
  )
}
