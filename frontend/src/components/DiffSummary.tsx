import { WORKTREE } from '@/lib/queries'
import type { Diff, DraftRef, Side, Version } from '@/client/types.gen'
import { DRAFT_LABEL } from '@/lib/drafts'
import { linesSummary, shortSha, versionLabel, versionSha, wordsSummary } from '@/lib/format'
import { TokenDeltaText } from './TokenEstimate'
import { VariableDiffChips, parseErrorText } from './VariableChips'
import { Notice } from './ui'

function sideText(version: Version | undefined, side: Side | DraftRef): string {
  if ('draft' in side) return DRAFT_LABEL // a draft side (design §21.3): its label, no rev
  if (version) return `${versionLabel(version)} ${versionSha(version)}`
  return side.rev === WORKTREE ? 'WT' : shortSha(side.rev)
}

/** "v11 9f8e7d6 → v12 a1b2c3d | +1 line · 4 changed | +14 −4 words | vars … | ≈ 412 → 443 tokens". */
export function DiffSummaryLine({
  diff,
  left,
  right,
}: {
  diff: Diff
  left: Version | undefined
  right: Version | undefined
}) {
  const sep = <span className="text-rule-strong">|</span>
  return (
    <div aria-label="Diff summary" className="flex flex-wrap items-center gap-2 text-ink-2">
      <span className="mono">
        <span className="text-del-text">{sideText(left, diff.left)}</span> →{' '}
        <span className="text-ins-text">{sideText(right, diff.right)}</span>
      </span>
      {sep}
      <span>{linesSummary(diff.summary)}</span>
      <span>{wordsSummary(diff.summary)}</span>
      {diff.variables && (
        <>
          {sep}
          <VariableDiffChips diff={diff.variables} />
        </>
      )}
      {sep}
      <TokenDeltaText delta={diff.tokens} />
    </div>
  )
}

/** Flags the backend raised: approximate matching, skipped word highlights, newlines, parse errors. */
export function DiffNotices({ diff }: { diff: Diff }) {
  const notes: string[] = []
  if (diff.coarse) {
    notes.push(
      'Large file: lines were matched approximately (coarse), so some changes may show as delete + insert.',
    )
  }
  if (diff.inline_skipped) {
    notes.push('A changed block is too large for word highlights; it is shown line by line.')
  }
  if (diff.newline_style_changed) notes.push('Newline style changed (CRLF / LF).')
  if (diff.variables?.left_error) {
    notes.push(`Left template does not parse (${parseErrorText(diff.variables.left_error)}).`)
  }
  if (diff.variables?.right_error) {
    notes.push(`Right template does not parse (${parseErrorText(diff.variables.right_error)}).`)
  }
  if (notes.length === 0) return null
  return (
    <div className="flex flex-col gap-1.5">
      {notes.map((note) => (
        <Notice key={note} tone="warn">
          {note}
        </Notice>
      ))}
    </div>
  )
}
