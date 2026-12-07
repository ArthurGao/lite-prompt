import { Fragment, type ReactNode } from 'react'
import type { Diff, DiffLine, Hunk } from '@/client/types.gen'
import type { DiffLayout } from '@/lib/search'

/*
 * Lays out the backend's diff (design §9). Nothing here compares text: lines, their kinds, line
 * numbers and word spans all come from the API. The split layout only places a run of deleted
 * lines beside the run of inserted lines that follows it.
 */

type Segment = { kind: 'equal' | 'delete' | 'insert'; start: number; end: number }

/**
 * Span offsets are positions in the backend's Python string, i.e. Unicode code points, so the
 * text is cut by code point (`Array.from`), not by UTF-16 unit.
 */
function segments(line: DiffLine, length: number): Segment[] {
  const spans = [...(line.spans ?? [])].sort((a, b) => a.start - b.start)
  const out: Segment[] = []
  let pos = 0
  for (const span of spans) {
    const start = Math.max(span.start, pos)
    const end = Math.min(span.end, length)
    if (start > pos) out.push({ kind: 'equal', start: pos, end: start })
    if (end > start) out.push({ kind: span.kind, start, end })
    pos = Math.max(pos, end)
  }
  if (pos < length) out.push({ kind: 'equal', start: pos, end: length })
  return out
}

/** Tabs anywhere and trailing spaces become visible marks (CSS draws them; the text is unchanged). */
function withVisibleWhitespace(chars: string[], seg: Segment, trailStart: number): ReactNode[] {
  const nodes: ReactNode[] = []
  let run = ''
  for (let i = seg.start; i < seg.end; i++) {
    const ch = chars[i] ?? ''
    const kind = ch === '\t' ? 'tab' : ch === ' ' && i >= trailStart ? 'space' : null
    if (!kind) {
      run += ch
      continue
    }
    if (run) nodes.push(run)
    run = ''
    nodes.push(
      <span key={i} data-ws={kind} className={`ws-${kind}`}>
        {ch}
      </span>,
    )
  }
  if (run) nodes.push(run)
  return nodes
}

function LineText({ line }: { line: DiffLine }) {
  const chars = Array.from(line.text)
  let trailStart = chars.length
  while (trailStart > 0 && /\s/.test(chars[trailStart - 1] ?? '')) trailStart--
  return (
    <span className="min-w-0 break-words whitespace-pre-wrap">
      {segments(line, chars.length).map((seg) => {
        const body = line.whitespace_only
          ? withVisibleWhitespace(chars, seg, trailStart)
          : chars.slice(seg.start, seg.end).join('')
        if (seg.kind === 'delete') {
          return (
            <del key={seg.start} className="rounded-[2px] bg-del-word no-underline">
              {body}
            </del>
          )
        }
        if (seg.kind === 'insert') {
          return (
            <ins key={seg.start} className="rounded-[2px] bg-ins-word no-underline">
              {body}
            </ins>
          )
        }
        return <Fragment key={seg.start}>{body}</Fragment>
      })}
    </span>
  )
}

const LINE_WASH = { equal: '', delete: 'bg-del-line', insert: 'bg-ins-line' } as const
const SR_PREFIX = { equal: '', delete: 'removed: ', insert: 'added: ' } as const

/** A line's `data-line`: its kind and numbers, the same in both layouts. */
export function lineId(line: DiffLine): string {
  return `${line.kind}:${line.left_no ?? ''}:${line.right_no ?? ''}`
}

/** The attributes every rendered line carries, so both layouts can be compared line for line. */
function lineAttrs(line: DiffLine) {
  return {
    'data-line': lineId(line),
    'data-kind': line.kind,
    ...(line.whitespace_only
      ? { 'data-whitespace-only': 'true', title: 'whitespace-only change' }
      : {}),
  }
}

function dim(line: DiffLine): string {
  return line.whitespace_only ? 'opacity-60' : ''
}

export function LineNo({ n }: { n: number | null }) {
  return (
    <span aria-hidden="true" className="w-10 flex-none pr-2.5 text-right text-muted select-none">
      {n ?? ''}
    </span>
  )
}

function SplitCell({ line, side }: { line: DiffLine | null; side: 'left' | 'right' }) {
  const border = side === 'right' ? 'border-l border-rule' : ''
  if (!line) return <div aria-hidden="true" className={`diff-gap ${border}`} />
  return (
    <div {...lineAttrs(line)} className={`flex min-w-0 pr-2.5 ${LINE_WASH[line.kind]} ${border}`}>
      <LineNo n={side === 'left' ? line.left_no : line.right_no} />
      <span className={`flex min-w-0 ${dim(line)}`}>
        <span className="sr-only">{SR_PREFIX[line.kind]}</span>
        <LineText line={line} />
      </span>
    </div>
  )
}

type SplitRow = { left: DiffLine | null; right: DiffLine | null }

/** Equal lines face themselves; a run of changes puts its deletions beside its insertions. */
export function splitRows(lines: DiffLine[]): SplitRow[] {
  const rows: SplitRow[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i] as DiffLine
    if (line.kind === 'equal') {
      rows.push({ left: line, right: line })
      i++
      continue
    }
    const deleted: DiffLine[] = []
    const inserted: DiffLine[] = []
    while (i < lines.length && (lines[i] as DiffLine).kind !== 'equal') {
      const changed = lines[i] as DiffLine
      ;(changed.kind === 'delete' ? deleted : inserted).push(changed)
      i++
    }
    for (let k = 0; k < Math.max(deleted.length, inserted.length); k++) {
      rows.push({ left: deleted[k] ?? null, right: inserted[k] ?? null })
    }
  }
  return rows
}

function UnifiedLine({ line }: { line: DiffLine }) {
  const sign = line.kind === 'delete' ? '−' : line.kind === 'insert' ? '+' : ''
  const signColour = line.kind === 'delete' ? 'text-del-mark' : 'text-ins-mark'
  return (
    <div {...lineAttrs(line)} className={`flex min-w-0 pr-2.5 ${LINE_WASH[line.kind]}`}>
      <LineNo n={line.left_no} />
      <LineNo n={line.right_no} />
      <span aria-hidden="true" className={`w-4 flex-none select-none ${signColour}`}>
        {sign}
      </span>
      <span className={`flex min-w-0 ${dim(line)}`}>
        <span className="sr-only">{SR_PREFIX[line.kind]}</span>
        <LineText line={line} />
      </span>
    </div>
  )
}

function hunkHeader(hunk: Hunk): string {
  return `@@ -${hunk.left_start},${hunk.left_len} +${hunk.right_start},${hunk.right_len} @@`
}

function firstLeftNo(hunk: Hunk): number | null {
  return hunk.lines.find((l) => l.left_no !== null)?.left_no ?? null
}

function lastLeftNo(hunk: Hunk): number | null {
  return hunk.lines.findLast((l) => l.left_no !== null)?.left_no ?? null
}

/** Unchanged lines hidden before `hunk`, read from the line numbers the API gave; null if unknown. */
function hiddenBefore(hunk: Hunk, previous: Hunk | undefined): number | null {
  const first = firstLeftNo(hunk)
  if (first === null) return null
  if (!previous) return first - 1
  const last = lastLeftNo(previous)
  return last === null ? null : first - last - 1
}

function Collapsed({ count, expand }: { count: number | null; expand?: ReactNode }) {
  if (count === 0) return null
  return (
    <div className="flex items-center gap-3 border-y border-rule bg-canvas px-2.5 py-0.5 text-[11px] text-muted">
      <span>⋯ {count === null ? 'unchanged lines' : `${count} unchanged line${count === 1 ? '' : 's'}`}</span>
      {expand}
    </div>
  )
}

/**
 * Side-by-side (default) or unified layout of one diff. `expand` is shown on each collapsed
 * unchanged region (the "show full file" control). Hunk headers stick to the top while scrolling.
 */
export function DiffView({
  diff,
  layout,
  headers,
  expand,
}: {
  diff: Diff
  layout: DiffLayout
  headers?: { left: ReactNode; right: ReactNode }
  expand?: ReactNode
}) {
  if (diff.hunks.length === 0) {
    return (
      <p className="rounded-md border border-rule bg-raised px-3 py-3 text-ink-2">
        No line differs between the two sides.
      </p>
    )
  }
  return (
    <div
      data-layout={layout}
      className="mono overflow-clip rounded-md border border-rule bg-raised leading-5"
    >
      {layout === 'split' && headers && (
        <div className="grid grid-cols-2 border-b border-rule font-sans text-[11px] text-muted">
          <div className="px-2.5 py-1.5">{headers.left}</div>
          <div className="border-l border-rule px-2.5 py-1.5">{headers.right}</div>
        </div>
      )}
      {diff.hunks.map((hunk, h) => (
        <section key={h} aria-label={`Hunk ${h + 1}`}>
          <Collapsed count={hiddenBefore(hunk, diff.hunks[h - 1])} expand={expand} />
          <div className="sticky top-0 z-10 border-b border-rule bg-surface px-2.5 py-0.5 text-[11px] text-muted">
            {hunkHeader(hunk)}
          </div>
          {layout === 'split'
            ? splitRows(hunk.lines).map((row, r) => (
                <div key={r} className="grid grid-cols-2">
                  <SplitCell line={row.left} side="left" />
                  <SplitCell line={row.right} side="right" />
                </div>
              ))
            : hunk.lines.map((line, l) => <UnifiedLine key={l} line={line} />)}
        </section>
      ))}
    </div>
  )
}
