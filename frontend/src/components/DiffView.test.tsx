import { render } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Diff } from '@/client/types.gen'
import { diff } from '@/test/fixtures'
import { DiffView, splitRows } from './DiffView'

function line(container: HTMLElement, key: string): HTMLElement {
  const found = container.querySelector<HTMLElement>(`[data-line="${key}"]`)
  if (!found) throw new Error(`no rendered line ${key}`)
  return found
}

function words(el: HTMLElement, tag: 'del' | 'ins'): string[] {
  return Array.from(el.querySelectorAll(tag)).map((n) => n.textContent ?? '')
}

/** The line keys a layout rendered, each once, in order of first appearance. */
function lineKeys(container: HTMLElement): string[] {
  const keys = Array.from(container.querySelectorAll('[data-line]')).map(
    (el) => el.getAttribute('data-line') ?? '',
  )
  return [...new Set(keys)]
}

describe('DiffView', () => {
  it.each(['split', 'unified'] as const)('puts each word span inside its own line (%s)', (layout) => {
    const { container } = render(<DiffView diff={diff} layout={layout} />)
    const deleted = line(container, 'delete:2:')
    expect(deleted).toHaveTextContent('Cite every claim.')
    expect(words(deleted, 'del')).toEqual(['.'])
    expect(words(deleted, 'ins')).toEqual([])
    const inserted = line(container, 'insert::2')
    expect(words(inserted, 'ins')).toEqual(['; once.'])
    expect(words(inserted, 'del')).toEqual([])
    // span offsets are code points: the emoji before the span must not shift it
    expect(words(line(container, 'insert::4'), 'ins')).toEqual(['kind'])
    expect(words(line(container, 'equal:1:1'), 'ins')).toEqual([])
  })

  it('renders the same lines side by side as unified', () => {
    const split = render(<DiffView diff={diff} layout="split" />)
    const splitKeys = lineKeys(split.container)
    split.unmount()
    const unified = render(<DiffView diff={diff} layout="unified" />)
    const expected = diff.hunks.flatMap((h) =>
      h.lines.map((l) => `${l.kind}:${l.left_no ?? ''}:${l.right_no ?? ''}`),
    )
    expect(lineKeys(unified.container)).toEqual(expected)
    expect([...splitKeys].sort()).toEqual([...expected].sort())
  })

  it('pairs a run of deletions with the insertions after it, padding the shorter side', () => {
    const rows = splitRows(diff.hunks[0]!.lines)
    expect(rows.map((r) => [r.left?.left_no ?? null, r.right?.right_no ?? null])).toEqual([
      [1, 1],
      [2, 2],
      [3, 3],
      [null, 4],
    ])
  })

  it('dims whitespace-only lines and marks their tabs and trailing spaces', () => {
    const { container } = render(<DiffView diff={diff} layout="unified" />)
    const ws = line(container, 'delete:3:')
    expect(ws).toHaveAttribute('data-whitespace-only', 'true')
    expect(ws).toHaveAttribute('title', 'whitespace-only change')
    expect(ws.querySelector('.opacity-60')).not.toBeNull()
    const marks = Array.from(ws.querySelectorAll('[data-ws]')).map((el) => el.getAttribute('data-ws'))
    // one leading tab, two trailing spaces; the space inside "Be terse." is not marked
    expect(marks).toEqual(['tab', 'space', 'space'])
    expect(ws.textContent).toContain('\tBe terse.  ')
    const normal = line(container, 'delete:2:')
    expect(normal).not.toHaveAttribute('data-whitespace-only')
    expect(normal.querySelector('.opacity-60')).toBeNull()
  })

  it('shows hunk headers and the unchanged lines collapsed between hunks', () => {
    const { getAllByText, getByText } = render(
      <DiffView diff={diff} layout="split" expand={<a href="#full">show full file</a>} />,
    )
    expect(getByText('@@ -1,3 +1,4 @@')).toHaveClass('sticky')
    expect(getByText('@@ -10,1 +11,1 @@')).toHaveClass('sticky')
    // lines 4–9 on the left are hidden between the two hunks
    expect(getByText('⋯ 6 unchanged lines')).toBeInTheDocument()
    expect(getAllByText('show full file')).toHaveLength(1)
  })

  it('renders HTML-looking prompt text as text', () => {
    const html: Diff = {
      ...diff,
      hunks: [
        {
          left_start: 1,
          left_len: 1,
          right_start: 1,
          right_len: 1,
          lines: [
            { kind: 'equal', left_no: 1, right_no: 1, text: '<b>{{ x }}</b>', spans: null, whitespace_only: false },
          ],
        },
      ],
    }
    const { container } = render(<DiffView diff={html} layout="unified" />)
    expect(container.querySelector('b')).toBeNull()
    expect(line(container, 'equal:1:1')).toHaveTextContent('<b>{{ x }}</b>')
  })

  it('says so when no line differs', () => {
    const { getByText } = render(<DiffView diff={{ ...diff, hunks: [] }} layout="split" />)
    expect(getByText('No line differs between the two sides.')).toBeInTheDocument()
  })
})
