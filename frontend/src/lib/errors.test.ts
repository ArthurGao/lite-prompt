import { describe, expect, it } from 'vitest'
import { errorMessage } from './errors'

describe('errorMessage', () => {
  it('reads the API envelope the generated client throws', () => {
    expect(errorMessage({ error: { code: 'git_error', message: 'fatal: boom' } })).toBe('fatal: boom')
  })
  it('reads a thrown Error (network failure)', () => {
    expect(errorMessage(new TypeError('Failed to fetch'))).toBe('Failed to fetch')
  })
  it('never shows an empty message', () => {
    expect(errorMessage({ detail: [] })).toBe('unknown error')
  })
})
