import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { content } from '@/test/fixtures'
import { ContentError, PromptText, placeholderParts, textLines } from './PromptText'

describe('PromptText', () => {
  it('numbers each line and renders markup as text', () => {
    const { container } = render(
      <PromptText content={content('WORKTREE', '<system>\n  {{ question }}\n')} />,
    )
    const rows = screen.getAllByRole('listitem')
    expect(rows.map((r) => r.textContent)).toEqual(['1<system>', '2  {{ question }}'])
    expect(container.querySelector('system')).toBeNull()
  })

  it('marks placeholders as text, leaving markup and JSON alone', () => {
    const line = '<b>{doc.Title}</b> {{ q }} ${user.name} {n:N2} {"k": 1} {expr}'
    const parts = placeholderParts(line)
    expect(parts.filter((p) => p.placeholder).map((p) => p.text)).toEqual([
      '{doc.Title}',
      '{{ q }}',
      '${user.name}',
      '{n:N2}',
      '{expr}',
    ])
    expect(parts.map((p) => p.text).join('')).toBe(line)

    const { container } = render(
      <PromptText content={content('WORKTREE', `${line}\n`)} markPlaceholders />,
    )
    expect(screen.getByRole('listitem').textContent).toBe(`1${line}`)
    expect(container.querySelector('b')).toBeNull()
    expect(
      Array.from(container.querySelectorAll('[data-placeholder]')).map((el) => el.textContent),
    ).toEqual(['{doc.Title}', '{{ q }}', '${user.name}', '{n:N2}', '{expr}'])
  })

  it('marks the placeholders the backend names (template.placeholders), and nothing else', () => {
    const line = 'Ticket {0} for {name,10}: skip ${a + b} and {"k": 1}, keep ${ total }.'
    expect(placeholderParts(line).filter((p) => p.placeholder).map((p) => p.text)).toEqual([
      '{0}',
      '{name,10}',
      '${ total }',
    ])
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
