import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { diff, versions } from '@/test/fixtures'
import { DiffNotices, DiffSummaryLine } from './DiffSummary'

describe('DiffSummaryLine', () => {
  it('reads sides, lines, words, variable changes and the token delta from the API', () => {
    const [, v3, v2] = versions.versions
    render(<DiffSummaryLine diff={diff} left={v2} right={v3} />)
    const summary = screen.getByLabelText('Diff summary')
    expect(summary.textContent).toBe(
      'v2 2222222 → v3 3333333|+1 line · 2 changed+14 −4 words|vars+ hits[].title|≈ 412 → 443 tokens (o200k)',
    )
  })

  it('says "vars unchanged" when no template name changed', () => {
    const same = {
      ...diff,
      variables: {
        ...diff.variables!,
        attributes: { added: [], removed: [], unchanged: ['hits[].title'] },
      },
    }
    render(<DiffSummaryLine diff={same} left={undefined} right={undefined} />)
    expect(screen.getByLabelText('Diff summary')).toHaveTextContent('2222222 → 3333333')
    expect(screen.getByText('vars unchanged')).toBeInTheDocument()
  })

  it('names a draft side "Draft" (the API echoes its label, never a rev)', () => {
    const [, , v2] = versions.versions
    const drafted = { ...diff, right: { path: 'prompts/answer.j2', draft: true as const } }
    render(<DiffSummaryLine diff={drafted} left={v2} right={undefined} />)
    expect(screen.getByLabelText('Diff summary').textContent).toMatch(/^v2 2222222 → Draft\|/)
  })
})

describe('DiffNotices', () => {
  it('shows nothing when the backend raised no flag', () => {
    const { container } = render(<DiffNotices diff={diff} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows coarse matching and skipped word highlights', () => {
    render(<DiffNotices diff={{ ...diff, coarse: true, inline_skipped: true }} />)
    expect(screen.getAllByRole('status').map((n) => n.textContent)).toEqual([
      'Large file: lines were matched approximately (coarse), so some changes may show as delete + insert.',
      'A changed block is too large for word highlights; it is shown line by line.',
    ])
  })
})
