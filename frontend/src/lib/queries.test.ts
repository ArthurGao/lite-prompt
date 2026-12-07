import { QueryClient } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockApi } from '@/test/render'
import {
  WORKTREE,
  contentQuery,
  draftAnalyzeQuery,
  draftDiffQuery,
  promptsQuery,
  versionsQuery,
} from './queries'

afterEach(() => vi.unstubAllGlobals())

describe('query freshness', () => {
  it('re-reads lists that carry working-copy state, keeps commit content forever', () => {
    // prompts / versions include `modified` and the WORKTREE row, which change on disk (§8.4)
    expect(promptsQuery('r', 'a').staleTime).toBe(5_000)
    expect(versionsQuery('r', 'a', 'p.md').staleTime).toBe(5_000)
    expect(contentQuery('r', 'a', 'p.md', 'f'.repeat(40)).staleTime).toBe(Infinity)
    expect(contentQuery('r', 'a', 'p.md', WORKTREE).staleTime).toBe(5_000)
  })

  it('waits for a path before asking for versions', () => {
    expect(versionsQuery('r', 'a', undefined).enabled).toBe(false)
    expect(versionsQuery('r', 'a', 'p.md').enabled).toBe(true)
  })
})

describe('draft queries', () => {
  const SHA = 'f'.repeat(40)
  const diffKey = (text: string) =>
    draftDiffQuery('r', 'a', { path: 'p.md', rev: SHA }, { side: 'right', path: 'p.md', text }, false).queryKey
  const analyzeKey = (text: string) => draftAnalyzeQuery('r', 'a', 'p.md', text).queryKey

  it('key a draft by a digest of its text, never by the text itself', () => {
    const text = 'a draft text that is not kept in the query cache keys\n'.repeat(50)
    for (const key of [diffKey(text), analyzeKey(text)]) {
      expect(JSON.stringify(key)).not.toContain('a draft text')
    }
    expect(diffKey(text)).toEqual(diffKey(text))
    expect(analyzeKey(text)).toEqual(analyzeKey(text))
    // one character changed, or one appended: another key
    expect(diffKey(text)).not.toEqual(diffKey(text.replace('draft', 'craft')))
    expect(analyzeKey(text)).not.toEqual(analyzeKey(`${text}!`))
  })

  it('aborts the request of a superseded draft query', async () => {
    const signals: AbortSignal[] = []
    mockApi((_url, request) => {
      signals.push(request.signal)
      return new Promise(() => undefined) // never answers
    })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const options = draftAnalyzeQuery('r', 'a', 'p.md', 'text')
    void client.fetchQuery(options).catch(() => undefined)
    await vi.waitFor(() => expect(signals).toHaveLength(1))
    expect(signals[0]?.aborted).toBe(false)
    await client.cancelQueries({ queryKey: options.queryKey })
    expect(signals[0]?.aborted).toBe(true)
  })
})
