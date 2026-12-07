import { Link } from '@tanstack/react-router'
import type { Version, VersionList } from '@/client/types.gen'
import { relativeAge, shortSha, versionLabel, versionSha } from '@/lib/format'
import { suggestedPicks, useSpot } from '@/lib/spotlight'
import { MarkChip, PaneTitle } from './ui'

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
  version,
  picked,
  suggested,
  onPick,
}: {
  side: Side
  version: Version
  picked: boolean
  /** The button the guide and the first-visit hint point at (`hl=lr`). */
  suggested: boolean
  onPick: (side: Side, rev: string) => void
}) {
  const style = PICK_STYLE[side]
  const spot = useSpot('lr', suggested)
  return (
    <button
      type="button"
      aria-pressed={picked}
      aria-label={`${side === 'left' ? 'Left' : 'Right'} side: ${versionLabel(version)}`}
      onClick={() => onPick(side, version.rev)}
      className={`rounded-[3px] border px-1 text-[11px] leading-4 font-semibold ${picked ? style.on : style.off} ${spot}`}
    >
      {style.letter}
    </button>
  )
}

/**
 * The versions of one prompt, newest first, with the working copy on top in amber. A row selects
 * the version shown; `L` / `R` pick the two sides of a compare.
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
  const byRev = new Map(list.versions.map((v) => [v.rev, v]))
  const leftVersion = left ? byRev.get(left) : undefined
  const rightVersion = right ? byRev.get(right) : undefined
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
        {leftVersion && rightVersion ? (
          <Link
            to="/repos/$repoId/compare"
            params={{ repoId }}
            search={(prev) => ({
              at: prev.at,
              left_path: list.id,
              left_rev: leftVersion.rev,
              right_path: list.id,
              right_rev: rightVersion.rev,
              view: 'split' as const,
              full: 0 as const,
            })}
            className={`rounded border border-rule-strong bg-raised px-2 py-0.5 font-medium text-ink hover:bg-hover ${compareSpot}`}
          >
            Compare{' '}
            <span className="mono text-del-text">{versionLabel(leftVersion)}</span> →{' '}
            <span className="mono text-ins-text">{versionLabel(rightVersion)}</span>
          </Link>
        ) : (
          <span className="text-muted">Pick L and R to compare.</span>
        )}
      </div>
      <ol aria-label="Versions">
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
                      version={version}
                      picked={isLeft}
                      suggested={version.rev === suggested.left}
                      onPick={onPick}
                    />
                    <PickButton
                      side="right"
                      version={version}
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
