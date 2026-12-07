import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AssistAnswer, AssistResult, Diff, DraftAnalysis, VersionList } from '@/client/types.gen'
import { type Draft, draftKey, loadDraft, newDraftKey, saveDraft } from '@/lib/drafts'
import {
  C2,
  CODE_ID,
  PATH,
  REPO_ID,
  SHA_NOW,
  V2,
  V3,
  codeContent,
  codeVersions,
  content,
  diff,
  localInfo,
  mixedPrompts,
  repo,
  versions,
} from '@/test/fixtures'
import { type RequestHandler, mockApi, renderApp } from '@/test/render'

const BASE = `/api/repos/${REPO_ID}`
const V2_TEXT = 'Answer tersely.\n{{ question }}\n'
const BANNER = 'Draft — only in this browser, not in git'
/** A base sha no longer on the main line (e.g. after a force-push): /content answers 404. */
const GONE = '5555555deadbeefdeadbeefdeadbeefdeadbeef0'

function analysis(estimate: number, variables: string[]): DraftAnalysis {
  return {
    tokens: { estimate, encoding: 'o200k_base' },
    variables: {
      variables,
      attributes: [],
      references: [],
      filters: [],
      dynamic_references: 0,
      parse_error: null,
    },
  }
}

/** A draft diff's answer: the fixture diff with these tokens and variable changes. */
function compared(right: number, added: string[], removed: string[], unchanged: string[]): Diff {
  const none = { added: [], removed: [], unchanged: [] }
  return {
    ...diff,
    tokens: { left: { estimate: 412, encoding: 'o200k_base' }, right: { estimate: right, encoding: 'o200k_base' } },
    variables: {
      variables: { added, removed, unchanged },
      attributes: none,
      references: none,
      filters: none,
      left_error: null,
      right_error: null,
    },
  }
}

function notFound(message: string) {
  return { status: 404, body: { error: { code: 'not_found', message } } }
}

type Posted = { path: string; body: Record<string, unknown>; token: string | null }

/**
 * The fixture API: one prompt file (PATH, v1–v3 and the working copy) and code prompts; v2's text
 * is V2_TEXT unless `v2Text` says otherwise. POSTs are recorded in `posts`.
 */
function api(
  options: {
    v2Text?: string
    analyze?: (body: Record<string, unknown>) => DraftAnalysis
    diff?: (body: Record<string, unknown>) => Diff
    patch?: string
    /** PATH's version list, read on each request; undefined answers 404 */
    versions?: () => VersionList | undefined
    /** revs whose /content answers 404 */
    missing?: string[]
    /** serve the assistant (local mode) with this button answer; none without it */
    assist?: AssistAnswer
  } = {},
) {
  const posts: Posted[] = []
  const handler: RequestHandler = async (url, request) => {
    const id = url.searchParams.get('path') ?? ''
    const rev = url.searchParams.get('rev') ?? ''
    if (request.method === 'POST') {
      const body = (await request.clone().json()) as Record<string, unknown>
      posts.push({ path: url.pathname, body, token: request.headers.get('x-lite-prompt-token') })
      if (url.pathname === `${BASE}/draft/analyze`) {
        return { body: options.analyze?.(body) ?? analysis(12, ['question']) }
      }
      if (url.pathname === `${BASE}/draft/diff`) {
        return { body: options.diff?.(body) ?? compared(12, [], [], ['question']) }
      }
      if (url.pathname === `${BASE}/draft/patch`) {
        return { body: options.patch ?? 'diff --git a/x b/x\n', contentType: 'text/x-diff' }
      }
      if (options.assist && url.pathname === '/api/assist/check') {
        return { body: { name: 'local', remaining_today: 99 } }
      }
      if (options.assist && url.pathname === `${BASE}/assist`) {
        return { body: body.follow_up ? { ...options.assist, result: null, text: 'Because.' } : options.assist }
      }
      return undefined
    }
    switch (url.pathname) {
      case '/api/info':
        return options.assist ? { body: { ...localInfo, assist: { needs_code: false, limits } } } : undefined
      case BASE:
        return { body: repo }
      case `${BASE}/prompts`:
        return { body: mixedPrompts }
      case `${BASE}/versions`:
        if (id === PATH) {
          const list = options.versions ? options.versions() : versions
          return list ? { body: list } : notFound('no prompt answer_system.j2 at this snapshot')
        }
        return id === CODE_ID ? { body: codeVersions(CODE_ID) } : undefined
      case `${BASE}/content`:
        if (rev === GONE || options.missing?.includes(rev)) return notFound('unknown rev')
        if (id === CODE_ID) return { body: codeContent(rev) }
        if (id !== PATH) return undefined
        return { body: content(rev, rev === V2 ? (options.v2Text ?? V2_TEXT) : undefined) }
    }
    return undefined
  }
  return { handler, posts }
}

const limits = { calls_per_code_per_day: 30, calls_per_day: 100 }

const RESULT: AssistResult = {
  verdict: null,
  summary: 'Say who reads the answer.',
  issues: [],
  suggestions: ['Name the reader.'],
  rewrite: 'You answer the reader.\n{{ question }}\n',
}

const ANSWER: AssistAnswer = {
  answer_id: 'b'.repeat(64),
  task: 'improve',
  cached: false,
  truncated: [],
  model: { id: 'fake-model', backend: 'fake' },
  remaining_today: 98,
  result: RESULT,
  text: null,
}

const EDIT_KEY = draftKey(repo, PATH)

function editor(): HTMLTextAreaElement {
  return screen.getByRole('textbox', { name: 'Draft text' })
}

function stored(key = EDIT_KEY): Draft | null {
  return loadDraft(key)
}

function draftKeys(): string[] {
  return Object.keys(localStorage).filter((k) => k.startsWith('lite-prompt:draft:'))
}

/** jsdom has no object URLs: record the downloaded blobs instead. */
function stubObjectUrls(): Blob[] {
  const blobs: Blob[] = []
  URL.createObjectURL = (blob: Blob) => {
    blobs.push(blob)
    return `blob:viewer.test/${blobs.length}`
  }
  URL.revokeObjectURL = () => undefined
  return blobs
}

beforeEach(() => {
  for (const key of draftKeys()) localStorage.removeItem(key)
})

afterEach(() => {
  delete (URL as { createObjectURL?: unknown }).createObjectURL
  delete (URL as { revokeObjectURL?: unknown }).revokeObjectURL
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Edit', () => {
  it('opens the editor on the version shown and creates the draft from it', async () => {
    mockApi(api().handler)
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${PATH}&rev=${V2}`)
    fireEvent.click(await screen.findByRole('link', { name: 'Edit' }))

    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, path: PATH, base_rev: V2 })
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    const draft = stored()
    expect(draft?.text).toBe(V2_TEXT)
    expect(draft?.base).toEqual({ path: PATH, rev: V2, number: 2 })
    expect(screen.queryByText(/This draft is based on/)).toBeNull()
  })

  it.each([
    [{ path: PATH, rev: V3, number: 3 }, 'This draft is based on v3'],
    [{ path: PATH, rev: 'WORKTREE', number: null }, 'This draft is based on the working copy'],
  ])('opens the existing draft as it is when its base is not the version shown (%j)', async (base, notice) => {
    const at = '2026-12-07T10:00:00Z'
    const kept: Draft = { text: 'Kept text.\n', base, created: at, updated: at }
    localStorage.setItem(EDIT_KEY, JSON.stringify(kept))
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${PATH}&rev=${V2}`)
    fireEvent.click(await screen.findByRole('link', { name: 'Edit' }))
    await waitFor(() => expect(editor().value).toBe('Kept text.\n'))
    expect(screen.getByText(notice).textContent).toBe(notice)
    expect(stored()).toEqual(kept)
  })

  it('focuses the text when Edit creates the draft, not when it reopens one', async () => {
    mockApi(api().handler)
    const first = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${PATH}&rev=${V2}`)
    fireEvent.click(await screen.findByRole('link', { name: 'Edit' }))
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    expect(document.activeElement).toBe(editor())
    first.unmount()

    // the draft now exists: Edit opens it as it is and leaves the focus on the page
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${PATH}&rev=${V2}`)
    fireEvent.click(await screen.findByRole('link', { name: 'Edit' }))
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    expect(document.activeElement).not.toBe(editor())
  })

  it('offers no Edit once the working copy shown is deleted on disk (final review M2)', async () => {
    let list: VersionList = versions
    mockApi(api({ versions: () => list }).handler)
    const { queryClient } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${PATH}&rev=WORKTREE`)
    expect((await screen.findByRole('link', { name: 'Edit' })).getAttribute('href')).toContain('base_rev=WORKTREE')

    // the file is deleted on disk: the same WORKTREE row, now `deleted`; its text stays cached
    list = {
      ...versions,
      versions: versions.versions.map((v) => (v.kind === 'worktree' ? { ...v, kind: 'deleted' as const } : v)),
    }
    await act(() => queryClient.invalidateQueries({ queryKey: ['versions'] }))
    await screen.findByText('This prompt is deleted in the working copy.')
    expect(screen.queryByRole('link', { name: 'Edit' })).toBeNull()
  })

  it('bases a draft opened on the working copy on WORKTREE', async () => {
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=WORKTREE`)
    await waitFor(() => expect(editor().value).toBe('You answer questions.\n{{ question }}\n'))
    expect(stored()?.base).toEqual({ path: PATH, rev: 'WORKTREE', number: null })
    const header = screen.getByRole('heading', { name: PATH }).parentElement
    expect(header?.textContent).toBe(`← Versions${PATH}draftbased on working copy`)
  })

  it('says only-in-this-browser in its banner', async () => {
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    const banner = await screen.findByText(BANNER)
    expect(banner.textContent).toBe(BANNER)
  })
})

describe('saving', () => {
  it('saves 500 ms after the last keystroke, and a reload restores the text', async () => {
    mockApi(api().handler)
    const url = `/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`
    const first = renderApp(url)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))

    vi.useFakeTimers()
    fireEvent.change(editor(), { target: { value: 'Answer briefly.\n{{ question }}\n' } })
    act(() => vi.advanceTimersByTime(499))
    expect(stored()?.text).toBe(V2_TEXT)
    act(() => vi.advanceTimersByTime(1))
    expect(stored()?.text).toBe('Answer briefly.\n{{ question }}\n')
    expect(stored()?.base).toEqual({ path: PATH, rev: V2, number: 2 })
    vi.useRealTimers()

    first.unmount()
    renderApp(url)
    await waitFor(() => expect(editor().value).toBe('Answer briefly.\n{{ question }}\n'))
  })

  it('keeps text typed just before the editor closes', async () => {
    mockApi(api().handler)
    const url = `/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`
    const first = renderApp(url)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    fireEvent.change(editor(), { target: { value: 'Typed, then left.' } })
    expect(stored()?.text).toBe(V2_TEXT) // not yet settled
    first.unmount()
    expect(stored()?.text).toBe('Typed, then left.')
    renderApp(url)
    await waitFor(() => expect(editor().value).toBe('Typed, then left.'))
  })

  it('keeps the text on screen and says so when the browser cannot keep drafts', async () => {
    mockApi(api().handler)
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('quota', 'QuotaExceededError')
    })
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Not saved: this browser cannot keep drafts.',
    )
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    fireEvent.change(editor(), { target: { value: 'Answer briefly.' } })
    await waitFor(() => expect(editor().value).toBe('Answer briefly.'))
    expect(screen.getByRole('alert').textContent).toBe('Not saved: this browser cannot keep drafts.')
    expect(stored()).toBeNull()
  })

  it('refuses a text over 100 000 characters, keeps it on screen and the last saved text', async () => {
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    const long = 'x'.repeat(100_001)
    fireEvent.change(editor(), { target: { value: long } })
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Not saved: drafts are at most 100 000 characters (this one has 100 001).',
    )
    expect(editor().value).toBe(long)
    expect(stored()?.text).toBe(V2_TEXT)
    // the last estimate is not shown for a text the server is not asked about
    const footer = screen.getByRole('group', { name: 'Draft analysis' })
    await waitFor(() => expect(footer.textContent).toBe('too long to analyse'))
  })

  it('keeps the editor and the typed text when a refetch drops the working-copy row', async () => {
    let list: VersionList = versions
    mockApi(api({ versions: () => list }).handler)
    const { queryClient } = renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=WORKTREE`)
    await waitFor(() => expect(editor().value).toBe('You answer questions.\n{{ question }}\n'))
    const created = stored()?.created
    fireEvent.change(editor(), { target: { value: 'Typed on the working copy.\n' } })

    // the file was committed elsewhere: no WORKTREE row any more
    list = { ...versions, versions: versions.versions.filter((v) => v.kind !== 'worktree') }
    await act(() => queryClient.invalidateQueries())
    expect(editor().value).toBe('Typed on the working copy.\n')
    expect(screen.queryByText(/cannot be edited/)).toBeNull()
    await waitFor(() => expect(stored()?.text).toBe('Typed on the working copy.\n'))
    expect(stored()?.base).toEqual({ path: PATH, rev: 'WORKTREE', number: null })
    expect(stored()?.created).toBe(created)
  })
})

describe('footer', () => {
  it('shows the token delta and the variables added and removed against the base, from /draft/diff', async () => {
    const { handler, posts } = api({
      diff: (body) =>
        JSON.stringify(body.right).includes('context')
          ? compared(37, ['context'], ['question'], [])
          : compared(12, [], [], ['question']),
    })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    const footer = screen.getByRole('group', { name: 'Draft analysis' })
    await waitFor(() =>
      expect(within(footer).getByTestId('tokens').textContent).toBe('≈ 412 → 12 tokens (o200k)'),
    )
    expect(footer.textContent).toBe('≈ 412 → 12 tokens (o200k)|vars unchanged')

    fireEvent.change(editor(), { target: { value: 'Use {{ context }}.\n' } })
    await waitFor(() =>
      expect(within(footer).getByTestId('tokens').textContent).toBe('≈ 412 → 37 tokens (o200k)'),
    )
    expect(within(footer).getByLabelText('Variable changes').textContent).toBe('vars+ context− question')
    const diffs = posts.filter((p) => p.path === `${BASE}/draft/diff`).map((p) => p.body)
    expect(diffs).toEqual([
      { at: SHA_NOW, left: { path: PATH, rev: V2 }, right: { path: PATH, text: V2_TEXT } },
      { at: SHA_NOW, left: { path: PATH, rev: V2 }, right: { path: PATH, text: 'Use {{ context }}.\n' } },
    ])
    expect(posts.filter((p) => p.path === `${BASE}/draft/analyze`)).toEqual([])
  })

  it('shows the estimate and the variable list of a new prompt, from /draft/analyze', async () => {
    const { handler, posts } = api({ analyze: () => analysis(12, ['question']) })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&new=prompts/summary.txt`)
    const footer = await screen.findByRole('group', { name: 'Draft analysis' })
    await waitFor(() => expect(within(footer).getByTestId('tokens').textContent).toBe('≈ 12 tokens (o200k)'))
    expect(within(footer).getByLabelText('Template variables').textContent).toBe('varsquestion')
    expect(posts.map((p) => [p.path, p.body])).toEqual([
      [`${BASE}/draft/analyze`, { at: SHA_NOW, path: 'prompts/summary.txt', text: '' }],
    ])
  })
})

describe('Discard', () => {
  it('asks in the app dialog, keeps the draft on Cancel and removes it only on confirm', async () => {
    mockApi(api().handler)
    const { router } = renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    expect(screen.queryByRole('dialog')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Discard' }))
    const dialog = screen.getByRole('dialog', { name: 'Discard this draft?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(stored()?.text).toBe(V2_TEXT)

    fireEvent.click(screen.getByRole('button', { name: 'Discard' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Discard' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, path: PATH })
    expect(stored()).toBeNull()
  })
})

describe('base gone', () => {
  it('says so, keeps editing, and patches and compares against the newest version', async () => {
    const at = '2026-12-07T10:00:00Z'
    const kept: Draft = { text: 'Answer briefly.\n', base: { path: PATH, rev: GONE, number: 5 }, created: at, updated: at }
    localStorage.setItem(EDIT_KEY, JSON.stringify(kept))
    const { handler, posts } = api()
    mockApi(handler)
    stubObjectUrls()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)

    const notice = await screen.findByText('base v5 is no longer on the main line')
    expect(notice.textContent).toBe('base v5 is no longer on the main line')
    expect(editor().value).toBe('Answer briefly.\n')
    expect(editor()).toBeEnabled()
    expect(screen.getByText('against the newest version (v3)').textContent).toBe('against the newest version (v3)')
    const compare = screen.getByRole('link', { name: 'Compare with base' })
    expect(new URLSearchParams(compare.getAttribute('href')?.split('?')[1]).get('left_rev')).toBe(V3)

    fireEvent.change(editor(), { target: { value: 'Answer in one line.\n' } })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Download patch' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Download patch' }))
    await waitFor(() => expect(posts.filter((p) => p.path === `${BASE}/draft/patch`)).toHaveLength(1))
    expect(posts.find((p) => p.path === `${BASE}/draft/patch`)?.body).toEqual({
      at: SHA_NOW,
      base: { path: PATH, rev: V3 },
      path: PATH,
      text: 'Answer in one line.\n',
    })
    const diffs = posts.filter((p) => p.path === `${BASE}/draft/diff`).map((p) => p.body.left)
    expect(new Set(diffs.map((left) => JSON.stringify(left)))).toEqual(
      new Set([JSON.stringify({ path: PATH, rev: V3 })]),
    )
    expect(stored()?.base).toEqual({ path: PATH, rev: GONE, number: 5 })
  })
})

describe('base not readable', () => {
  const at = '2026-12-07T10:00:00Z'
  const keep = (base: Draft['base']) =>
    localStorage.setItem(EDIT_KEY, JSON.stringify({ text: 'Kept.\n', base, created: at, updated: at }))

  async function expectTextOnlyDownload(blobs: Blob[]) {
    const footer = screen.getByRole('group', { name: 'Draft analysis' })
    await waitFor(() => expect(within(footer).getByTestId('tokens').textContent).toBe('— tokens'))
    expect(within(footer).getByLabelText('no estimate: the base version cannot be read')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download patch' })).toBeDisabled()
    expect(screen.getByText('Download gives the text as typed (LF newlines).')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Download' }))
    expect(await blobs[0]?.text()).toBe('Kept.\n')
  }

  it('says why when the prompt’s versions cannot be read, and Download gives the text', async () => {
    keep({ path: PATH, rev: V2, number: 2 })
    mockApi(api({ versions: () => undefined }).handler)
    const blobs = stubObjectUrls()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)
    const notice = await screen.findByText(/Cannot read this prompt’s versions/)
    expect(notice.textContent).toBe(
      'Cannot read this prompt’s versions: no prompt answer_system.j2 at this snapshot',
    )
    await expectTextOnlyDownload(blobs)
  })

  it('says so when the base is gone and no version is left to fall back to', async () => {
    keep({ path: PATH, rev: GONE, number: 5 })
    mockApi(api({ versions: () => ({ ...versions, versions: [versions.versions[0]!] }) }).handler)
    const blobs = stubObjectUrls()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)
    expect((await screen.findByText(/no longer on the main line/)).textContent).toBe(
      'base v5 is no longer on the main line',
    )
    expect(
      screen.getByText('No version of this prompt is left to compare or patch against.'),
    ).toBeInTheDocument()
    await expectTextOnlyDownload(blobs)
  })

  it('shows “—” with a reason when the base text cannot be read', async () => {
    keep({ path: PATH, rev: 'WORKTREE', number: null })
    mockApi(api({ missing: ['WORKTREE'] }).handler)
    const blobs = stubObjectUrls()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)
    expect((await screen.findByText(/Cannot read the base version/)).textContent).toBe(
      'Cannot read the base version: unknown rev',
    )
    await expectTextOnlyDownload(blobs)
  })
})

describe('Download patch', () => {
  it('posts the draft with the base’s CRLF newlines and downloads the answer', async () => {
    const crlf = 'Answer tersely.\r\n{{ question }}\r\n'
    const patch = `diff --git a/${PATH} b/${PATH}\n--- a/${PATH}\n+++ b/${PATH}\n`
    const { handler, posts } = api({ v2Text: crlf, patch })
    mockApi(handler)
    const blobs = stubObjectUrls()
    const clicked: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download)
    })
    document.head.insertAdjacentHTML('beforeend', '<meta name="lite-prompt-token" content="tok-9">')
    try {
      renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
      // a textarea shows (and hands back) LF
      await waitFor(() => expect(editor().value).toBe('Answer tersely.\n{{ question }}\n'))
      fireEvent.change(editor(), { target: { value: 'Answer briefly.\n{{ question }}\n' } })
      fireEvent.click(screen.getByRole('button', { name: 'Download patch' }))

      await waitFor(() => expect(clicked).toEqual(['answer_system.j2.patch']))
      const sent = posts.filter((p) => p.path === `${BASE}/draft/patch`)
      expect(sent.map((p) => p.body)).toEqual([
        {
          at: SHA_NOW,
          base: { path: PATH, rev: V2 },
          path: PATH,
          text: 'Answer briefly.\r\n{{ question }}\r\n',
        },
      ])
      expect(sent[0]?.token).toBe('tok-9')
      expect(await blobs[0]?.text()).toBe(patch)
      // the footer's compare sends the same newlines, so it does not report every line changed
      await waitFor(() =>
        expect(posts.filter((p) => p.path === `${BASE}/draft/diff`).map((p) => p.body.right)).toContainEqual({
          path: PATH,
          text: 'Answer briefly.\r\n{{ question }}\r\n',
        }),
      )
    } finally {
      document.head.querySelector('meta[name="lite-prompt-token"]')?.remove()
    }
  })

  it.each([
    ['LF', V2_TEXT],
    ['CRLF', 'Answer tersely.\r\n{{ question }}\r\n'],
  ])('is off with “no changes against the base” while the draft equals its base (%s)', async (_, v2Text) => {
    const { handler, posts } = api({ v2Text })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    // the base is read: the footer's compare went out
    await waitFor(() => expect(posts.filter((p) => p.path === `${BASE}/draft/diff`)).toHaveLength(1))
    expect(screen.getByRole('button', { name: 'Download patch' })).toBeDisabled()
    expect(screen.getByText('no changes against the base').textContent).toBe('no changes against the base')

    fireEvent.change(editor(), { target: { value: 'Answer briefly.\n{{ question }}\n' } })
    expect(screen.getByRole('button', { name: 'Download patch' })).toBeEnabled()
    expect(screen.queryByText('no changes against the base')).toBeNull()
    expect(posts.filter((p) => p.path === `${BASE}/draft/patch`)).toEqual([])
  })

  it('is hidden for a prompt in code, which says why; the footer diffs it under its id', async () => {
    const { handler, posts } = api()
    mockApi(handler)
    const blobs = stubObjectUrls()
    const clicked: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download)
    })
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${encodeURIComponent(CODE_ID)}&base_rev=${C2}`)
    await waitFor(() => expect(editor().value).toBe(codeContent(C2).text))
    expect(screen.queryByRole('button', { name: 'Download patch' })).toBeNull()
    expect(
      screen.getByText('No patch for a prompt in code: its draft exports the text only.'),
    ).toBeInTheDocument()
    // Download gives the text as it is, under the symbol's name
    fireEvent.click(screen.getByRole('button', { name: 'Download' }))
    expect(clicked).toEqual(['Ppm.DraftService.BuildPrompt.systemPrompt@2.txt'])
    expect(await blobs[0]?.text()).toBe(codeContent(C2).text)
    await waitFor(() =>
      expect(posts.filter((p) => p.path === `${BASE}/draft/diff`).map((p) => p.body)).toEqual([
        {
          at: SHA_NOW,
          left: { path: CODE_ID, rev: C2 },
          right: { path: CODE_ID, text: codeContent(C2).text },
        },
      ]),
    )
  })

  it('makes a new-file patch for a new draft', async () => {
    const { handler, posts } = api()
    mockApi(handler)
    stubObjectUrls()
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&new=prompts/summary.txt`)
    await waitFor(() => expect(editor().value).toBe(''))
    fireEvent.change(editor(), { target: { value: 'Summarise {{ doc }}.\n' } })
    fireEvent.click(screen.getByRole('button', { name: 'Download patch' }))
    await waitFor(() => expect(posts.filter((p) => p.path === `${BASE}/draft/patch`)).toHaveLength(1))
    expect(posts.find((p) => p.path === `${BASE}/draft/patch`)?.body).toEqual({
      at: SHA_NOW,
      base: null,
      path: 'prompts/summary.txt',
      text: 'Summarise {{ doc }}.\n',
    })
  })
})

describe('New draft', () => {
  async function openForm() {
    mockApi(api().handler)
    const view = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    fireEvent.click(await screen.findByRole('button', { name: 'New draft' }))
    return view
  }

  it('refuses a path with `..` and creates nothing', async () => {
    const { router } = await openForm()
    fireEvent.change(screen.getByRole('textbox', { name: 'New prompt path' }), { target: { value: '../x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(screen.getByRole('alert').textContent).toBe(
      'A draft path is relative, with no empty, “.” or “..” segment.',
    )
    expect(draftKeys()).toEqual([])
    expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}`)
  })

  it.each([
    ['/abs.txt', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['a/b/', 'A draft path is relative, with no empty, “.” or “..” segment.'],
    ['a\\b.txt', 'A draft path has no control character, backslash or double quote.'],
    ['a"b.txt', 'A draft path has no control character, backslash or double quote.'],
    ['a\tb.txt', 'A draft path has no control character, backslash or double quote.'],
    ['x'.repeat(256), 'A draft path is 1 to 255 characters.'],
    ['', 'A draft path is 1 to 255 characters.'],
    ['src/a.cs#Sym', 'A new prompt is a file: its path has no “#”.'],
  ])('refuses %j', async (path, message) => {
    await openForm()
    fireEvent.change(screen.getByRole('textbox', { name: 'New prompt path' }), { target: { value: path } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(screen.getByRole('alert').textContent).toBe(message)
    expect(draftKeys()).toEqual([])
  })

  it('refuses the path of an existing prompt, which has Edit instead', async () => {
    const { router } = await openForm()
    fireEvent.change(screen.getByRole('textbox', { name: 'New prompt path' }), { target: { value: PATH } })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    expect(screen.getByRole('alert').textContent).toBe('A prompt already lives at this path.')
    expect(draftKeys()).toEqual([])
    expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}`)
  })

  it('opens an empty editor on a valid path and keeps the draft with no base', async () => {
    const { router } = await openForm()
    fireEvent.change(screen.getByRole('textbox', { name: 'New prompt path' }), {
      target: { value: 'prompts/summary.txt' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, new: 'prompts/summary.txt' })
    await waitFor(() => expect(editor().value).toBe(''))
    const draft = loadDraft(newDraftKey(repo, 'prompts/summary.txt'))
    expect(draft?.text).toBe('')
    expect(draft?.base).toBeNull()
    const header = screen.getByRole('heading', { name: 'prompts/summary.txt' }).parentElement
    expect(header?.textContent).toBe('← Versionsprompts/summary.txtdraftnew prompt')
  })

  it('focuses the text of a draft just created, so typing goes straight in', async () => {
    const { router } = await openForm()
    fireEvent.change(screen.getByRole('textbox', { name: 'New prompt path' }), {
      target: { value: 'prompts/summary.txt' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Create' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    await waitFor(() => expect(document.activeElement).toBe(editor()))
  })

  it('leaves the focus alone when it reopens a new-prompt draft kept earlier', async () => {
    const at = '2026-12-07T10:00:00Z'
    saveDraft(newDraftKey(repo, 'prompts/summary.txt'), { text: 'Kept.\n', base: null, created: at, updated: at })
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&new=prompts%2Fsummary.txt`)
    await waitFor(() => expect(editor().value).toBe('Kept.\n'))
    expect(document.activeElement).toBe(document.body)
  })

  it('refuses a bad path in the URL too, creating nothing', async () => {
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&new=..%2Fx`)
    expect((await screen.findByRole('alert')).textContent).toBe(
      'A draft path is relative, with no empty, “.” or “..” segment.',
    )
    expect(screen.queryByRole('textbox', { name: 'Draft text' })).toBeNull()
    expect(draftKeys()).toEqual([])
  })
})

describe('prompts pane', () => {
  it('chips prompts with a draft and lists new-prompt drafts under Drafts', async () => {
    const at = '2026-12-07T10:00:00Z'
    localStorage.setItem(
      draftKey(repo, PATH),
      JSON.stringify({ text: 'x', base: { path: PATH, rev: V2, number: 2 }, created: at, updated: at }),
    )
    localStorage.setItem(
      newDraftKey(repo, 'prompts/summary.txt'),
      JSON.stringify({ text: '', base: null, created: at, updated: at }),
    )
    // another ref of the same source: not this repo's draft
    localStorage.setItem(
      newDraftKey({ ...repo, ref: 'dev' }, 'prompts/other.txt'),
      JSON.stringify({ text: '', base: null, created: at, updated: at }),
    )
    mockApi(api().handler)
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await screen.findByRole('navigation', { name: 'Prompts' })
    await within(nav).findByText('answer_system.j2')
    expect(within(nav).getAllByText('draft').map((chip) => chip.closest('a')?.title)).toEqual([PATH])

    const drafts = within(nav).getByRole('list', { name: 'Drafts' })
    const links = within(drafts).getAllByRole('link')
    expect(links.map((a) => a.textContent)).toEqual(['summary.txtprompts'])
    fireEvent.click(links[0]!)
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, new: 'prompts/summary.txt' })
  })

  it('chips a prompt as soon as a draft of it is saved in this tab, without navigating', async () => {
    mockApi(api().handler)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await screen.findByRole('navigation', { name: 'Prompts' })
    await within(nav).findByText('answer_system.j2')
    expect(within(nav).queryAllByText('draft')).toEqual([])
    expect(within(nav).queryByRole('list', { name: 'Drafts' })).toBeNull()

    const at = '2026-12-07T10:00:00Z'
    act(() => {
      saveDraft(draftKey(repo, PATH), { text: 'x', base: { path: PATH, rev: V2, number: 2 }, created: at, updated: at })
      saveDraft(newDraftKey(repo, 'prompts/summary.txt'), { text: '', base: null, created: at, updated: at })
    })
    expect(within(nav).getAllByText('draft').map((chip) => chip.closest('a')?.title)).toEqual([PATH])
    const drafts = within(nav).getByRole('list', { name: 'Drafts' })
    expect(within(drafts).getAllByRole('link').map((a) => a.textContent)).toEqual(['summary.txtprompts'])
  })
})

describe('assistant on the editor', () => {
  const ASSIST = `${BASE}/assist`

  /** Opens the editor's assistant panel once it is ready; returns it. */
  async function openPanel() {
    fireEvent.click(await screen.findByRole('button', { name: 'Assistant' }))
    const panel = screen.getByRole('complementary', { name: 'Assistant' })
    await within(panel).findByText('local · 99 left today')
    return panel
  }

  it('an edit draft offers both buttons and sends the draft, in its base’s newlines, as target and right', async () => {
    const { handler, posts } = api({ v2Text: 'Answer tersely.\r\n{{ question }}\r\n', assist: ANSWER })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe('Answer tersely.\n{{ question }}\n')) // a textarea's value has LF
    fireEvent.change(editor(), { target: { value: 'Answer briefly.\n{{ question }}\n' } })
    const panel = await openPanel()
    const sent = { path: PATH, text: 'Answer briefly.\r\n{{ question }}\r\n' }

    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    expect(posts.filter((post) => post.path === ASSIST).at(-1)?.body).toEqual({
      task: 'improve',
      at: SHA_NOW,
      target: sent,
    })

    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await waitFor(() => expect(posts.filter((post) => post.path === ASSIST)).toHaveLength(2))
    expect(posts.filter((post) => post.path === ASSIST).at(-1)?.body).toEqual({
      task: 'review_change',
      at: SHA_NOW,
      left: { path: PATH, rev: V2 },
      right: sent,
    })
  })

  it('an edit draft offers its buttons only once the base text is read, then sends the base’s newlines', async () => {
    // final review (Task 14 m3): asked before, the text went with LF, and Review this change
    // appearing later started the panel over, dropping the answer
    const at = '2026-12-07T10:00:00Z'
    const kept: Draft = { text: 'Answer briefly.\n', base: { path: PATH, rev: V2, number: 2 }, created: at, updated: at }
    localStorage.setItem(EDIT_KEY, JSON.stringify(kept))
    const { handler, posts } = api({ v2Text: 'Answer tersely.\r\n', assist: ANSWER })
    let release = () => {}
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    mockApi(async (url, request) => {
      if (url.pathname === `${BASE}/content` && url.searchParams.get('rev') === V2) await held
      return handler(url, request)
    })
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)
    await waitFor(() => expect(editor().value).toBe('Answer briefly.\n'))
    const panel = await openPanel()
    expect(within(panel).queryByRole('button', { name: 'Suggest improvements' })).toBeNull()
    expect(within(panel).queryByRole('button', { name: 'Review this change' })).toBeNull()

    act(() => release())
    fireEvent.click(await within(panel).findByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeInTheDocument()
    expect(posts.filter((post) => post.path === ASSIST).map((post) => post.body)).toEqual([
      { task: 'improve', at: SHA_NOW, target: { path: PATH, text: 'Answer briefly.\r\n' } },
    ])
  })

  it('a draft whose base cannot be read still offers Suggest improvements, on the text as typed', async () => {
    const at = '2026-12-07T10:00:00Z'
    const kept: Draft = { text: 'Kept.\n', base: { path: PATH, rev: 'WORKTREE', number: null }, created: at, updated: at }
    localStorage.setItem(EDIT_KEY, JSON.stringify(kept))
    const { handler, posts } = api({ missing: ['WORKTREE'], assist: ANSWER })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}`)
    await screen.findByText(/Cannot read the base version/)
    const panel = await openPanel()
    expect(within(panel).queryByRole('button', { name: 'Review this change' })).toBeNull()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    expect(posts.filter((post) => post.path === ASSIST).map((post) => post.body)).toEqual([
      { task: 'improve', at: SHA_NOW, target: { path: PATH, text: 'Kept.\n' } },
    ])
  })

  it('a new-prompt draft offers Suggest improvements only', async () => {
    const { handler, posts } = api({ assist: ANSWER })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&new=prompts%2Fsummary.txt`)
    await waitFor(() => expect(editor().value).toBe(''))
    fireEvent.change(editor(), { target: { value: 'Summarise {{ doc }}.\n' } })
    const panel = await openPanel()
    expect(within(panel).queryByRole('button', { name: 'Review this change' })).toBeNull()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    expect(posts.filter((post) => post.path === ASSIST).map((post) => post.body)).toEqual([
      { task: 'improve', at: SHA_NOW, target: { path: 'prompts/summary.txt', text: 'Summarise {{ doc }}.\n' } },
    ])
  })

  it('follows up on the text it was asked about, not a later edit', async () => {
    const { handler, posts } = api({ assist: ANSWER })
    mockApi(handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    const panel = await openPanel()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)

    fireEvent.change(editor(), { target: { value: 'Typed after the answer.\n' } })
    expect(within(panel).getByText(RESULT.summary)).toBeInTheDocument() // the answer stays
    fireEvent.change(within(panel).getByPlaceholderText('Ask a follow-up…'), { target: { value: 'why?' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Ask' }))
    await within(panel).findByText('Because.')
    expect(posts.filter((post) => post.path === ASSIST).at(-1)?.body).toEqual({
      task: 'improve',
      at: SHA_NOW,
      target: { path: PATH, text: V2_TEXT },
      follow_up: { first_answer: RESULT, question: 'why?' },
    })
  })

  it('Use as draft puts the rewrite into the editor at once while the draft is its base', async () => {
    mockApi(api({ assist: ANSWER }).handler)
    const { router } = renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    const panel = await openPanel()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))

    await waitFor(() => expect(editor().value).toBe(RESULT.rewrite))
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(stored()?.text).toBe(RESULT.rewrite))
    expect(stored()?.base).toEqual({ path: PATH, rev: V2, number: 2 })
    expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`)
  })

  it('Use as draft on an edited draft asks first; Cancel keeps the text, Replace puts the rewrite in', async () => {
    mockApi(api({ assist: ANSWER }).handler)
    renderApp(`/repos/${REPO_ID}/draft?at=${SHA_NOW}&path=${PATH}&base_rev=${V2}`)
    await waitFor(() => expect(editor().value).toBe(V2_TEXT))
    fireEvent.change(editor(), { target: { value: 'My own words.\n' } })
    const panel = await openPanel()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)

    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    const dialog = await screen.findByRole('dialog', { name: 'Replace the draft?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(editor().value).toBe('My own words.\n')

    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Replace' }))
    await waitFor(() => expect(editor().value).toBe(RESULT.rewrite))
    await waitFor(() => expect(stored()?.text).toBe(RESULT.rewrite))
  })
})
