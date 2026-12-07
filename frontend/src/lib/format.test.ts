import { describe, expect, it } from 'vitest'
import {
  duration,
  linesSummary,
  relativeAge,
  shortDuration,
  shortSha,
  versionLabel,
  versionSha,
  wordsSummary,
} from './format'

describe('shortSha', () => {
  it('keeps the first seven characters', () => {
    expect(shortSha('a1b2c3d4e5f60718293a4b5c6d7e8f9012345678')).toBe('a1b2c3d')
  })
})

describe('relativeAge', () => {
  const now = Date.parse('2026-12-07T12:00:00Z')
  it.each([
    ['2026-12-07T11:59:30Z', 'now'],
    ['2026-12-07T11:55:00Z', '5m'],
    ['2026-12-07T09:00:00Z', '3h'],
    ['2026-12-05T12:00:00Z', '2d'],
    ['2026-11-27T12:00:00Z', '10d'],
    ['2026-11-16T12:00:00Z', '3w'],
    ['2026-08-01T12:00:00Z', '4mo'],
    ['2024-12-01T12:00:00Z', '2y'],
  ])('%s → %s', (iso, expected) => {
    expect(relativeAge(iso, now)).toBe(expected)
  })
  it('is empty for a missing or unreadable date', () => {
    expect(relativeAge(null, now)).toBe('')
    expect(relativeAge('yesterday', now)).toBe('')
  })
})

describe('version labels', () => {
  it('numbers commits and names the pseudo-versions', () => {
    expect(versionLabel({ kind: 'commit', number: 12 })).toBe('v12')
    expect(versionLabel({ kind: 'worktree', number: null })).toBe('WT')
    expect(versionSha({ kind: 'commit', rev: 'a1b2c3d4e5f6' })).toBe('a1b2c3d')
    expect(versionSha({ kind: 'worktree', rev: 'WORKTREE' })).toBe('working')
  })
})

describe('diff summary text', () => {
  const zero = { lines_added: 0, lines_removed: 0, lines_changed: 0, words_added: 0, words_removed: 0 }
  it('leaves out zero parts and pluralises', () => {
    expect(linesSummary({ ...zero, lines_added: 1, lines_changed: 4 })).toBe('+1 line · 4 changed')
    expect(linesSummary({ ...zero, lines_added: 2, lines_removed: 3 })).toBe('+2 lines · −3 lines')
    expect(linesSummary(zero)).toBe('no line changes')
  })
  it('shows words added and removed', () => {
    expect(wordsSummary({ ...zero, words_added: 14, words_removed: 4 })).toBe('+14 −4 words')
  })
})

describe('duration', () => {
  it.each([
    [120, '2 minutes', '2 min'],
    [60, '1 minute', '1 min'],
    [90, '90 seconds', '90 s'],
    [1, '1 second', '1 s'],
  ])('%i s reads "%s", short "%s"', (seconds, long, short) => {
    expect(duration(seconds)).toBe(long)
    expect(shortDuration(seconds)).toBe(short)
  })
})
