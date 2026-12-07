import { describe, expect, it } from 'vitest'
import { byCode, errorMessage } from './errors'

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

describe('byCode', () => {
  const table = { busy: 'Busy.' }
  it('finds a code in the table', () => {
    expect(byCode(table, 'busy')).toBe('Busy.')
  })
  it("knows only the table's own codes, nothing inherited, and no code at all", () => {
    expect(byCode(table, 'constructor')).toBeUndefined()
    expect(byCode(table, '__proto__')).toBeUndefined()
    expect(byCode(table, null)).toBeUndefined()
  })
})
