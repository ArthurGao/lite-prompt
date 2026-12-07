import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { content } from '@/test/fixtures'
import { ContentError, PromptText, textLines } from './PromptText'

describe('PromptText', () => {
  it('numbers each line and renders markup as text', () => {
    const { container } = render(
      <PromptText content={content('WORKTREE', '<system>\n  {{ question }}\n')} />,
    )
    const rows = screen.getAllByRole('listitem')
    expect(rows.map((r) => r.textContent)).toEqual(['1<system>', '2  {{ question }}'])
    expect(container.querySelector('system')).toBeNull()
  })

  it('keeps a missing final newline and blank lines', () => {
    expect(textLines('a\n\nb')).toEqual(['a', '', 'b'])
    expect(textLines('a\n')).toEqual(['a'])
  })
})

describe('ContentError', () => {
  it('explains a binary version as a message, not an error', () => {
    render(<ContentError error={{ error: { code: 'not_text', message: 'binary content' } }} />)
    const message = screen.getByText('This version is not text, so there is nothing to show.')
    expect(message).toHaveAttribute('data-code', 'not_text')
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('explains a version over the size bound', () => {
    render(<ContentError error={{ error: { code: 'too_large', message: 'over 1 MB' } }} />)
    expect(screen.getByText('This version is larger than 1 MB, so it is not read.')).toHaveAttribute(
      'data-code',
      'too_large',
    )
  })

  it('shows any other failure as an error with the API message', () => {
    render(<ContentError error={{ error: { code: 'git_error', message: 'fatal: bad object' } }} />)
    expect(screen.getByRole('alert').textContent).toBe('Cannot load this version: fatal: bad object')
  })
})
