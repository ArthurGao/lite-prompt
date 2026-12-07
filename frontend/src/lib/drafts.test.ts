import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  type Draft,
  discardDraft,
  draftKey,
  listDrafts,
  loadDraft,
  newDraftKey,
  newDraftPathError,
  saveDraft,
  useDraft,
  useDrafts,
  withBaseNewlines,
} from './drafts'

const REPO = { source: 'github.com/acme/prompts', ref: 'main' }
const OTHER = { source: 'github.com/acme/prompts', ref: 'dev' }

function draft(text: string, base: Draft['base'] = null): Draft {
  return { text, base, created: '2026-12-07T10:00:00Z', updated: '2026-12-07T10:05:00Z' }
}

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

describe('keys', () => {
  it('builds edit and new-prompt keys from source and ref', () => {
    expect(draftKey(REPO, 'prompts/p1.j2')).toBe(
      'lite-prompt:draft:github.com%2Facme%2Fprompts@main:edit:prompts%2Fp1.j2',
    )
    expect(newDraftKey(REPO, 'prompts/x.md')).toBe(
      'lite-prompt:draft:github.com%2Facme%2Fprompts@main:new:prompts%2Fx.md',
    )
  })
})

describe('save / load / discard', () => {
  it('round-trips a draft, including a working-copy base', () => {
    const key = draftKey(REPO, 'p1')
    const d = draft('hello', { path: 'a.md', rev: 'WORKTREE', number: null })
    expect(saveDraft(key, d)).toBe('saved')
    expect(loadDraft(key)).toEqual(d)
    discardDraft(key)
    expect(loadDraft(key)).toBeNull()
  })

  it('refuses more than 100 000 characters and stores nothing', () => {
    const key = draftKey(REPO, 'p1')
    expect(saveDraft(key, draft('x'.repeat(100_001)))).toBe('too_large')
    expect(localStorage.getItem(key)).toBeNull()
    expect(saveDraft(key, draft('x'.repeat(100_000)))).toBe('saved')
  })

  it('answers unavailable instead of throwing when setItem throws', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError')
    })
    expect(saveDraft(draftKey(REPO, 'p1'), draft('a'))).toBe('unavailable')
  })

  it('returns null for a corrupt or wrongly shaped stored value', () => {
    const key = draftKey(REPO, 'p1')
    localStorage.setItem(key, '{not json')
    expect(loadDraft(key)).toBeNull()
    localStorage.setItem(key, JSON.stringify({ text: 5 }))
    expect(loadDraft(key)).toBeNull()
  })
})

describe('listDrafts', () => {
  it('lists edit and new drafts of that repo only', () => {
    saveDraft(draftKey(REPO, 'p1'), draft('one', { path: 'a.md', rev: 'abc', number: 3 }))
    saveDraft(newDraftKey(REPO, 'b/new.md'), draft('two'))
    saveDraft(draftKey(OTHER, 'p9'), draft('other ref'))
    localStorage.setItem('unrelated', 'x')
    const rows = listDrafts(REPO).sort((a, b) => a.path.localeCompare(b.path))
    // an edit draft's path is its prompt id (what its key names), never its base's path
    expect(rows.map((r) => [r.promptId, r.path, r.draft.text])).toEqual([
      [null, 'b/new.md', 'two'],
      ['p1', 'p1', 'one'],
    ])
    expect(rows[1]?.key).toBe(draftKey(REPO, 'p1'))
  })
})

describe('key collisions', () => {
  it('keeps an edit draft of a file named `new:x.md` apart from a new draft for `x.md`', () => {
    saveDraft(draftKey(REPO, 'new:x.md'), draft('edit', { path: 'new:x.md', rev: 'abc', number: 1 }))
    saveDraft(newDraftKey(REPO, 'x.md'), draft('fresh'))
    const rows = listDrafts(REPO).sort((a, b) => a.draft.text.localeCompare(b.draft.text))
    expect(rows.map((r) => [r.promptId, r.path, r.draft.text])).toEqual([
      ['new:x.md', 'new:x.md', 'edit'],
      [null, 'x.md', 'fresh'],
    ])
  })

  it('never shows one repo the drafts of another whose raw source@ref: text overlaps', () => {
    const a = { source: 'a', ref: 'b@c' }
    const b = { source: 'a@b', ref: 'c' }
    saveDraft(draftKey(a, 'p'), draft('in a'))
    saveDraft(draftKey(b, 'p'), draft('in b'))
    expect(listDrafts(a).map((r) => r.draft.text)).toEqual(['in a'])
    expect(listDrafts(b).map((r) => r.draft.text)).toEqual(['in b'])
    const s = { source: 's', ref: 'main' }
    const t = { source: 's@main:x', ref: 'r' }
    saveDraft(draftKey(s, 'p'), draft('in s'))
    saveDraft(draftKey(t, 'q'), draft('in t'))
    expect(listDrafts(s).map((r) => r.draft.text)).toEqual(['in s'])
    expect(listDrafts(t).map((r) => r.draft.text)).toEqual(['in t'])
  })
})

describe('blocked storage', () => {
  it('returns [] from listDrafts and null from loadDraft when reads throw', () => {
    saveDraft(draftKey(REPO, 'p1'), draft('a'))
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    vi.spyOn(Storage.prototype, 'key').mockImplementation(() => {
      throw new DOMException('blocked', 'SecurityError')
    })
    expect(loadDraft(draftKey(REPO, 'p1'))).toBeNull()
    expect(listDrafts(REPO)).toEqual([])
  })
})

describe('withBaseNewlines', () => {
  it('converts bare LF to CRLF when the base uses CRLF', () => {
    expect(withBaseNewlines('a\nb\n', 'x\r\ny\r\n')).toBe('a\r\nb\r\n')
  })
  it('never doubles existing CRLF', () => {
    expect(withBaseNewlines('a\r\nb\nc', 'x\r\ny\r\n')).toBe('a\r\nb\r\nc')
  })
  it('leaves text alone for an LF or missing base', () => {
    expect(withBaseNewlines('a\nb\n', 'x\ny\n')).toBe('a\nb\n')
    expect(withBaseNewlines('a\nb\n', null)).toBe('a\nb\n')
  })
})

describe('useDraft', () => {
  it('saves, discards and re-reads on a storage event', () => {
    const key = draftKey(REPO, 'p1')
    const { result } = renderHook(() => useDraft(key))
    expect(result.current[0]).toBeNull()
    act(() => {
      expect(result.current[1](draft('mine'))).toBe('saved')
    })
    expect(result.current[0]?.text).toBe('mine')
    act(() => {
      localStorage.setItem(key, JSON.stringify(draft('from another tab')))
      window.dispatchEvent(new StorageEvent('storage', { key }))
    })
    expect(result.current[0]?.text).toBe('from another tab')
    act(() => result.current[2]())
    expect(result.current[0]).toBeNull()
    expect(localStorage.getItem(key)).toBeNull()
  })
})

describe('useDrafts', () => {
  it('lists this repo’s drafts and follows saves in this tab and in other tabs', () => {
    const { result } = renderHook(() => useDrafts(REPO))
    expect(result.current).toEqual([])
    act(() => {
      saveDraft(draftKey(REPO, 'p1'), draft('mine', { path: 'p1', rev: 'abc', number: 1 }))
    })
    expect(result.current.map((r) => [r.promptId, r.draft.text])).toEqual([['p1', 'mine']])
    act(() => {
      localStorage.setItem(newDraftKey(REPO, 'x.md'), JSON.stringify(draft('from another tab')))
      window.dispatchEvent(new StorageEvent('storage', { key: newDraftKey(REPO, 'x.md') }))
    })
    expect(result.current.map((r) => r.draft.text).sort()).toEqual(['from another tab', 'mine'])
    act(() => discardDraft(draftKey(REPO, 'p1')))
    expect(result.current.map((r) => r.draft.text)).toEqual(['from another tab'])
  })

  it('keeps the same list between renders while nothing changed', () => {
    saveDraft(draftKey(REPO, 'p1'), draft('one'))
    const { result, rerender } = renderHook(() => useDrafts(REPO))
    const first = result.current
    rerender()
    expect(result.current).toBe(first)
  })
})

describe('newDraftPathError', () => {
  it.each([
    ['prompts/summary.txt', null],
    ['a', null],
    ['x'.repeat(255), null],
    ['', 'A draft path is 1 to 255 characters.'],
    ['x'.repeat(256), 'A draft path is 1 to 255 characters.'],
    // 255 code points that are 510 UTF-16 units: the server counts code points
    ['😀'.repeat(255), null],
    ['a\u0000b', 'A draft path has no control character, backslash or double quote.'],
    ['a\u001fb', 'A draft path has no control character, backslash or double quote.'],
    ['a\u007fb', 'A draft path has no control character, backslash or double quote.'],
    ['a\\b', 'A draft path has no control character, backslash or double quote.'],
    ['a"b', 'A draft path has no control character, backslash or double quote.'],
    ['/abs', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['a//b', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['a/', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['./a', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['a/../b', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['..a/b.', null],
    ['src/a.cs#Sym', 'A new prompt is a file: its path has no “#”.'],
  ])('%j → %j', (path, error) => {
    expect(newDraftPathError(path)).toBe(error)
  })
})
