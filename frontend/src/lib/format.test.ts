import { describe, expect, it } from 'vitest'
import { shortSha } from './format'

describe('shortSha', () => {
  it('keeps the first seven characters', () => {
    expect(shortSha('a1b2c3d4e5f60718293a4b5c6d7e8f9012345678')).toBe('a1b2c3d')
  })
})
