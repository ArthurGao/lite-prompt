import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { TokenDeltaText, TokenEstimate } from './TokenEstimate'

describe('TokenEstimate', () => {
  it('labels a count as an o200k estimate', () => {
    render(<TokenEstimate tokens={{ estimate: 412, encoding: 'o200k_base' }} />)
    expect(screen.getByTestId('tokens').textContent).toBe('≈ 412 tokens (o200k)')
  })

  it('groups thousands without rounding', () => {
    render(<TokenEstimate tokens={{ estimate: 120_431 }} />)
    expect(screen.getByTestId('tokens').textContent).toBe('≈ 120,431 tokens (o200k)')
  })

  it('shows "—" with the reason as a tooltip when there is no count, never 0', () => {
    render(<TokenEstimate tokens={{ estimate: null, reason: 'tokenizer download failed' }} />)
    expect(screen.getByTestId('tokens').textContent).toBe('— tokens')
    expect(screen.getByText('—')).toHaveAttribute('title', 'tokenizer download failed')
  })

  it('treats a version without a count object as unknown', () => {
    render(<TokenEstimate tokens={null} />)
    expect(screen.getByTestId('tokens').textContent).toBe('— tokens')
    expect(screen.getByText('—')).toHaveAttribute('title', 'no token count available')
  })
})

describe('TokenDeltaText', () => {
  it('shows both sides of the estimate', () => {
    render(<TokenDeltaText delta={{ left: { estimate: 412 }, right: { estimate: 443 } }} />)
    expect(screen.getByTestId('tokens').textContent).toBe('≈ 412 → 443 tokens (o200k)')
  })

  it('keeps the known side and explains the missing one', () => {
    render(
      <TokenDeltaText
        delta={{ left: { estimate: null, reason: 'too large' }, right: { estimate: 443 } }}
      />,
    )
    expect(screen.getByTestId('tokens').textContent).toBe('≈ — → 443 tokens (o200k)')
    expect(screen.getByText('—')).toHaveAttribute('title', 'too large')
  })
})
