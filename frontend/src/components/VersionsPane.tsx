import { Link } from '@tanstack/react-router'
import type { VersionList } from '@/client/types.gen'
import { describeBase } from '@/lib/draftBase'
import { DRAFT, DRAFT_ELSEWHERE, DRAFT_LABEL, type Draft, draftKey, useDraft } from '@/lib/drafts'
import { relativeAge, shortSha, versionLabel, versionSha } from '@/lib/format'
import { versionByRev } from '@/lib/prompts'
import { useSnapshot } from '@/lib/snapshot'
import { suggestedPicks, useSpot } from '@/lib/spotlight'
import { BUTTON, MarkChip, PaneTitle } from './ui'

export type Side = 'left' | 'right'

const PICK_STYLE: Record<Side, { on: string; off: string; letter: string }> = {
  left: {
    letter: 'L',
    on: 'border-del-mark bg-del-mark text-white',
    off: 'border-rule-strong text-muted hover:border-del-mark hover:text-del-text',
  },
  right: {
    letter: 'R',
    on: 'border-ins-mark bg-ins-mark text-white',
    off: 'border-rule-strong text-muted hover:border-ins-mark hover:text-ins-text',
  },
}

function PickButton({
  side,
  rev,
  label,
  picked,
  suggested = false,
  onPick,
}: {
  side: Side
  rev: string
  /** "v2", "WT" or "Draft" */
  label: string
  picked: boolean
  /** The button the guide and the first-visit hint point at (`hl=lr`). */
  suggested?: boolean
  onPick: (side: Side, rev: string) => void
}) {
  const style = PICK_STYLE[side]
  const spot = useSpot('lr', suggested)
  return (
    <button
      type="button"
      aria-pressed={picked}
      aria-label={`${side === 'left' ? 'Left' : 'Right'} side: ${label}`}
      onClick={() => onPick(side, rev)}
      className={`rounded-[3px] border px-1 text-[11px] leading-4 font-semibold ${picked ? style.on : style.off} ${spot}`}
    >
      {style.letter}
    </button>
  )
}

/**
 * The prompt's draft in this browser as a pseudo-version (design §21.1): its row opens the editor,
 * `L` / `R` make it a compare side.
 */
function DraftRow({
  repoId,
  promptId,
  draft,
  baseText,
  left,
  right,
  onPick,
}: {
  repoId: string
  promptId: string
  draft: Draft
  /** What the draft is based on (`describeBase`); empty for a draft with no base. */
  baseText: string
  left: string | undefined
  right: string | undefined
  onPick: (side: Side, rev: string) => void
}) {
  const picked = left === DRAFT || right === DRAFT
  return (
    <li className={`border-b border-canvas ${picked ? 'bg-hover' : ''}`}>
      <div className="flex items-baseline gap-1.5 px-3.5 pt-1">
        <Link
          to="/repos/$repoId/draft"
          params={{ repoId }}
          search={(prev) => ({ at: prev.at, path: promptId })}
          title="Draft — only in this browser, not in git"
          className="flex min-w-0 flex-1 items-baseline gap-1.5"
        >
          <span className="min-w-8 flex-none rounded-[3px] bg-select px-1 text-[11px] font-medium text-ink">
            {DRAFT_LABEL}
          </span>
        </Link>
        <PickButton side="left" rev={DRAFT} label={DRAFT_LABEL} picked={left === DRAFT} onPick={onPick} />
        <PickButton side="right" rev={DRAFT} label={DRAFT_LABEL} picked={right === DRAFT} onPick={onPick} />
        <span className="w-6 flex-none text-right text-[11px] text-muted" title={draft.updated}>
          {relativeAge(draft.updated)}
        </span>
      </div>
      <p data-testid="draft-base" className="truncate px-3.5 pb-1 pl-[3.25rem] text-ink-2">
        {baseText}
      </p>
    </li>
  )
}

/**
 * The versions of one prompt, newest first, with the working copy on top in amber and this
 * browser's draft above it. A row selects the version shown; `L` / `R` pick the two sides of a
 * compare, at most one of them the draft.
 */
export function VersionsPane({
  repoId,
  list,
  selectedRev,
  left,
  right,
  onPick,
}: {
  repoId: string
  list: VersionList
  selectedRev: string | undefined
  left: string | undefined
  right: string | undefined
  onPick: (side: Side, rev: string) => void
}) {
  const { repo } = useSnapshot()
  const [draft] = useDraft(draftKey(repo, list.id))
  // a side's label, or undefined while it names nothing here (a draft this browser does not have)
  const sideLabel = (rev: string | undefined): string | undefined => {
    if (rev === DRAFT) return draft ? DRAFT_LABEL : undefined
    const version = versionByRev(list.versions, rev)
    return version && versionLabel(version)
  }
  const draftElsewhere = !draft && (left === DRAFT || right === DRAFT)
  const leftLabel = sideLabel(left)
  const rightLabel = sideLabel(right)
  const oldest = list.versions.findLast((v) => v.kind === 'commit')
  const suggested = suggestedPicks(list.versions)
  const compareSpot = useSpot('compare')
  return (
    <>
      <PaneTitle>
        <span>Versions · {list.versions.filter((v) => v.kind === 'commit').length}</span>
        <span>L / R</span>
      </PaneTitle>
      <div className="flex items-center gap-2 px-3.5 pb-2">
        {left && right && leftLabel && rightLabel ? (
          <Link
            to="/repos/$repoId/compare"
            params={{ repoId }}
            search={(prev) => ({
              at: prev.at,
              left_path: list.id,
              left_rev: left,
              right_path: list.id,
              right_rev: right,
              view: 'split' as const,
              full: 0 as const,
            })}
            className={`${BUTTON} font-medium ${compareSpot}`}
          >
            Compare{' '}
            <span className="mono text-del-text">{leftLabel}</span> →{' '}
            <span className="mono text-ins-text">{rightLabel}</span>
          </Link>
        ) : draftElsewhere ? (
          <span className="text-ink-2">{DRAFT_ELSEWHERE}</span>
        ) : (
          <span className="text-muted">Pick L and R to compare.</span>
        )}
      </div>
      <ol aria-label="Versions">
        {draft && (
          <DraftRow
            repoId={repoId}
            promptId={list.id}
            draft={draft}
            baseText={draft.base ? describeBase(draft.base, list.versions) : ''}
            left={left}
            right={right}
            onPick={onPick}
          />
        )}
        {list.versions.map((version) => {
          const selected = version.rev === selectedRev
          const pickable = version.kind !== 'deleted'
          const isLeft = version.rev === left
          const isRight = version.rev === right
          const wash =
            version.kind === 'commit'
              ? isLeft || isRight
                ? 'bg-hover'
                : ''
              : 'bg-warn-wash'
          return (
            <li
              key={version.rev}
              className={`border-b border-canvas ${wash} ${
                selected ? 'shadow-[inset_2px_0_0_var(--focus)]' : ''
              }`}
            >
              <div className="flex items-baseline gap-1.5 px-3.5 pt-1">
                <Link
                  to="/repos/$repoId"
                  params={{ repoId }}
                  search={(prev) => ({ ...prev, rev: version.rev })}
                  aria-current={selected ? 'true' : undefined}
                  className="flex min-w-0 flex-1 items-baseline gap-1.5"
                >
                  <span
                    className={`mono w-8 flex-none font-medium ${version.kind === 'commit' ? '' : 'text-warn-text'}`}
                  >
                    {versionLabel(version)}
                  </span>
                  <span className="mono text-[11px] text-ink-2">{versionSha(version)}</span>
                  {version.marks.map((mark) => (
                    <MarkChip key={mark.tag} mark={mark} versionLabel={versionLabel(version)} />
                  ))}
                  {version.is_merge && <span className="text-[11px] text-muted">merge</span>}
                </Link>
                {pickable && (
                  <>
                    <PickButton
                      side="left"
                      rev={version.rev}
                      label={versionLabel(version)}
                      picked={isLeft}
                      suggested={version.rev === suggested.left}
                      onPick={onPick}
                    />
                    <PickButton
                      side="right"
                      rev={version.rev}
                      label={versionLabel(version)}
                      picked={isRight}
                      suggested={version.rev === suggested.right}
                      onPick={onPick}
                    />
                  </>
                )}
                <span
                  className="w-6 flex-none text-right text-[11px] text-muted"
                  title={version.date ?? undefined}
                >
                  {version.kind === 'commit' ? relativeAge(version.date) : 'now'}
                </span>
              </div>
              <p className="truncate px-3.5 pb-1 pl-[3.25rem] text-ink-2" title={version.subject ?? undefined}>
                {version.kind === 'worktree'
                  ? 'uncommitted edits'
                  : version.kind === 'deleted'
                    ? 'deleted in working copy'
                    : version.subject}
              </p>
            </li>
          )
        })}
      </ol>
      {list.history_start === 'added' && oldest && (
        <p className="px-3.5 py-2 text-[11px] text-muted">
          History starts at <span className="mono">{shortSha(oldest.rev)}</span> (added).
        </p>
      )}
    </>
  )
}
