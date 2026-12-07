import { describe, expect, it } from 'vitest'
import { WORKTREE, contentQuery, promptsQuery, versionsQuery } from './queries'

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
