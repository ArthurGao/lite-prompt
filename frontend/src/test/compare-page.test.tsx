import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Draft, draftKey } from '@/lib/drafts'
import {
  OTHER_PATH,
  OTHER_V1,
  PATH,
  REPO_ID,
  SHA_NOW,
  V2,
  V3,
  content,
  diff,
  otherVersions,
  prompts,
  repo,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, type RequestHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
})

const api: ApiHandler = (url) => {
  const base = `/api/repos/${REPO_ID}`
  switch (url.pathname) {
    case base:
      return { body: repo }
    case `${base}/prompts`:
      return { body: prompts }
    case `${base}/versions`: {
      const path = url.searchParams.get('path')
      if (path === PATH) return { body: versions }
      if (path === OTHER_PATH) return { body: otherVersions }
      return undefined
    }
    case `${base}/diff`:
      return { body: diff }
  }
  return undefined
}

function compareUrl(extra = '') {
  const p = encodeURIComponent(PATH)
  return `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${p}&left_rev=${V2}&right_path=${p}&right_rev=${V3}${extra}`
}

function diffRequests(fetchMock: ReturnType<typeof mockApi>): URLSearchParams[] {
  return fetchMock.mock.calls
    .map(([request]) => new URL(request.url))
    .filter((url) => url.pathname === `/api/repos/${REPO_ID}/diff`)
    .map((url) => url.searchParams)
}

describe('compare page', () => {
  it('asks for the diff of the two sides at the URL snapshot and shows its summary', async () => {
    const fetchMock = mockApi(api)
    renderApp(compareUrl())
    const summary = await screen.findByLabelText('Diff summary')
    expect(summary).toHaveTextContent('v2 2222222 → v3 3333333')
    expect(screen.getByTestId('tokens').textContent).toBe('≈ 412 → 443 tokens (o200k)')
    expect(Object.fromEntries(diffRequests(fetchMock)[0]!)).toEqual({
      at: SHA_NOW,
      left_path: PATH,
      left_rev: V2,
      right_path: PATH,
      right_rev: V3,
    })
    expect(document.querySelector('[data-layout]')).toHaveAttribute('data-layout', 'split')
  })

  it('switches to the unified layout through the URL', async () => {
    mockApi(api)
    const { router } = renderApp(compareUrl())
    await screen.findByLabelText('Diff summary')
    fireEvent.click(screen.getByRole('link', { name: 'Unified' }))
    await waitFor(() => expect(router.state.location.search).toMatchObject({ view: 'unified' }))
    expect(document.querySelector('[data-layout]')).toHaveAttribute('data-layout', 'unified')
    expect(screen.getByRole('link', { name: 'Unified' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Side by side' })).not.toHaveAttribute('aria-current')
  })

  it('asks for the whole file (context=-1) with full=1', async () => {
    const fetchMock = mockApi(api)
    renderApp(compareUrl('&full=1'))
    await screen.findByLabelText('Diff summary')
    expect(diffRequests(fetchMock)[0]!.get('context')).toBe('-1')
    const toggle = screen.getByRole('button', { name: 'Show full file' })
    expect(toggle.tagName).toBe('BUTTON')
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
  })

  it('toggles the whole file with a real button that writes full=1 to the URL', async () => {
    const fetchMock = mockApi(api)
    const { router } = renderApp(compareUrl())
    await screen.findByLabelText('Diff summary')
    const toggle = screen.getByRole('button', { name: 'Show full file' })
    expect(toggle.tagName).toBe('BUTTON')
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    fireEvent.click(toggle)
    await waitFor(() => expect(router.state.location.search).toMatchObject({ full: 1 }))
    await waitFor(() =>
      expect(diffRequests(fetchMock).map((q) => q.get('context'))).toEqual([null, '-1']),
    )
  })

  it('compares against another prompt chosen for the right side, at its newest version', async () => {
    const fetchMock = mockApi(api)
    const { router } = renderApp(compareUrl())
    await screen.findByLabelText('Diff summary')
    const picker = screen.getByRole('combobox', { name: 'Right prompt' })
    await waitFor(() => expect(picker).toBeEnabled())
    fireEvent.change(picker, { target: { value: OTHER_PATH } })
    await waitFor(() =>
      expect(router.state.location.search).toMatchObject({
        left_path: PATH,
        left_rev: V2,
        right_path: OTHER_PATH,
        right_rev: OTHER_V1,
      }),
    )
    await waitFor(() =>
      expect(diffRequests(fetchMock).map((q) => q.get('right_path'))).toContain(OTHER_PATH),
    )
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(`${PATH} → ${OTHER_PATH}`)
  })

  it('shows a diff failure with the API message', async () => {
    mockApi((url) =>
      url.pathname.endsWith('/diff')
        ? { status: 404, body: { error: { code: 'not_found', message: 'rev not in history' } } }
        : api(url),
    )
    renderApp(compareUrl())
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Cannot load the diff: rev not in history',
    )
  })

  it('asks for both sides, and requests no diff, while one side has no version', async () => {
    const fetchMock = mockApi(api)
    const p = encodeURIComponent(PATH)
    renderApp(
      `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${p}&left_rev=${V2}&right_path=${p}`,
    )
    expect(await screen.findByText('Pick a prompt and a version for both sides.')).toBeInTheDocument()
    expect(diffRequests(fetchMock)).toEqual([])
  })
})

describe('compare with a draft', () => {
  const at = '2026-12-07T10:00:00Z'
  const BASE = `/api/repos/${REPO_ID}`
  const keep = (text: string, base: Draft['base']) =>
    localStorage.setItem(draftKey(repo, PATH), JSON.stringify({ text, base, created: at, updated: at }))

  beforeEach(() => {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith('lite-prompt:draft:')) localStorage.removeItem(key)
    }
  })

  /** The fixture API plus /content (v3's text is `v3Text`) and POST /draft/diff, recorded in `posts`. */
  function draftApi(v3Text = 'You answer questions.\n{{ question }}\n') {
    const posts: { path: string; body: unknown }[] = []
    const handler: RequestHandler = async (url, request) => {
      if (request.method === 'POST') {
        posts.push({ path: url.pathname, body: await request.clone().json() })
        if (url.pathname !== `${BASE}/draft/diff`) return undefined
        return { body: { ...diff, left: { path: PATH, rev: V2 }, right: { path: PATH, draft: true } } }
      }
      if (url.pathname === `${BASE}/content`) {
        const rev = url.searchParams.get('rev') ?? ''
        return { body: content(rev, rev === V3 ? v3Text : undefined) }
      }
      return api(url)
    }
    return { handler, posts }
  }

  function draftUrl(left = V2, right = 'DRAFT') {
    const p = encodeURIComponent(PATH)
    return `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${p}&left_rev=${left}&right_path=${p}&right_rev=${right}`
  }

  it('fills the draft side from this browser and asks for a draft diff', async () => {
    keep('Answer in one line.\n{{ question }}\n', { path: PATH, rev: V3, number: 3 })
    const { handler, posts } = draftApi()
    const fetchMock = mockApi(handler)
    renderApp(draftUrl())
    const summary = await screen.findByLabelText('Diff summary')
    expect(summary.textContent).toMatch(/^v2 2222222 → Draft/)
    expect(posts).toEqual([
      {
        path: `${BASE}/draft/diff`,
        body: {
          at: SHA_NOW,
          left: { path: PATH, rev: V2 },
          right: { path: PATH, text: 'Answer in one line.\n{{ question }}\n' },
        },
      },
    ])
    expect(diffRequests(fetchMock)).toEqual([])
    expect(screen.getByText('Draft — only in this browser, not in git').textContent).toBe(
      'Draft — only in this browser, not in git',
    )
    const edit = screen.getByRole('link', { name: 'Edit draft' })
    const href = new URL(edit.getAttribute('href') ?? '', 'http://x')
    expect(href.pathname).toBe(`/repos/${REPO_ID}/draft`)
    expect(Object.fromEntries(href.searchParams)).toEqual({ at: SHA_NOW, path: PATH })
    expect(screen.getByTestId('draft-side-header').textContent).toBe('Draft · based on v3 · 3333333')
  })

  it('gives the draft its base’s CRLF newlines, as the editor does', async () => {
    keep('One.\nTwo.\n', { path: PATH, rev: V3, number: 3 })
    const { handler, posts } = draftApi('Uno.\r\nDos.\r\n')
    mockApi(handler)
    renderApp(draftUrl())
    await screen.findByLabelText('Diff summary')
    expect(posts.map((p) => (p.body as { right: unknown }).right)).toEqual([{ path: PATH, text: 'One.\r\nTwo.\r\n' }])
  })

  it('puts the draft on the left as well, with the right side a version', async () => {
    keep('Answer in one line.\n', { path: PATH, rev: V3, number: 3 })
    const { handler, posts } = draftApi()
    mockApi(handler)
    renderApp(draftUrl('DRAFT', V2))
    await screen.findByLabelText('Diff summary')
    expect(posts.map((p) => p.body)).toEqual([
      { at: SHA_NOW, left: { path: PATH, text: 'Answer in one line.\n' }, right: { path: PATH, rev: V2 } },
    ])
  })

  it('says the draft lives in another browser when this one has none, and asks for nothing', async () => {
    const { handler, posts } = draftApi()
    const fetchMock = mockApi(handler)
    renderApp(draftUrl())
    const notice = await screen.findByText(/this draft lives in another browser/)
    expect(notice.textContent).toBe(
      'Not here: this draft lives in another browser. Drafts are kept only in the browser they were written in.',
    )
    expect(screen.queryByLabelText('Diff summary')).toBeNull()
    expect(posts).toEqual([])
    expect(diffRequests(fetchMock)).toEqual([])
  })

  it('refuses two draft sides and asks for nothing', async () => {
    keep('x\n', { path: PATH, rev: V3, number: 3 })
    const { handler, posts } = draftApi()
    const fetchMock = mockApi(handler)
    renderApp(draftUrl('DRAFT', 'DRAFT'))
    expect((await screen.findByText(/one side of a compare/)).textContent).toBe(
      'Only one side of a compare can be a draft; pick a version for the other side.',
    )
    expect(posts).toEqual([])
    expect(diffRequests(fetchMock)).toEqual([])
  })

  it('offers the draft in the version pickers, on one side at a time', async () => {
    keep('x\n', { path: PATH, rev: V3, number: 3 })
    const { handler } = draftApi()
    mockApi(handler)
    const { router } = renderApp(compareUrl())
    await screen.findByLabelText('Diff summary')
    const right = screen.getByRole('combobox', { name: 'Right version' })
    await waitFor(() => expect(right).toBeEnabled())
    const draftOption = (select: HTMLElement) =>
      within(select).getByRole('option', { name: 'Draft · based on v3 · 3333333' }) as HTMLOptionElement
    expect(draftOption(right).value).toBe('DRAFT')
    expect(draftOption(right).disabled).toBe(false)
    fireEvent.change(right, { target: { value: 'DRAFT' } })
    await waitFor(() => expect(router.state.location.search).toMatchObject({ left_rev: V2, right_rev: 'DRAFT' }))
    await screen.findByTestId('draft-side-header')
    expect(draftOption(screen.getByRole('combobox', { name: 'Left version' })).disabled).toBe(true)
  })

  it('names the draft’s base without “no longer on the main line” while the versions load', async () => {
    keep('x\n', { path: PATH, rev: V3, number: 3 })
    const { handler } = draftApi()
    mockApi((url, request) =>
      url.pathname === `${BASE}/versions` ? new Promise(() => undefined) : handler(url, request),
    )
    renderApp(draftUrl())
    const right = await screen.findByRole('combobox', { name: 'Right version' })
    const option = within(right).getByRole('option', { name: /^Draft/ })
    expect(option.textContent).toBe('Draft · based on v3 · 3333333')
    expect(screen.queryByText(/no longer on the main line/)).toBeNull()
  })

  it('says why and asks for no diff when the draft’s base cannot be read', async () => {
    keep('Kept.\n', { path: PATH, rev: 'WORKTREE', number: null })
    const { handler, posts } = draftApi()
    const fetchMock = mockApi((url, request) =>
      url.pathname === `${BASE}/content` && url.searchParams.get('rev') === 'WORKTREE'
        ? { status: 404, body: { error: { code: 'not_found', message: 'unknown rev' } } }
        : handler(url, request),
    )
    renderApp(draftUrl())
    expect((await screen.findByText(/Cannot read the base version/)).textContent).toBe(
      'Cannot read the base version: unknown rev',
    )
    expect(screen.queryByLabelText('Diff summary')).toBeNull()
    expect(posts).toEqual([])
    expect(diffRequests(fetchMock)).toEqual([])
  })

  it('heads a draft whose base is gone so, and sends it in the newest version’s newlines', async () => {
    const GONE = '5555555deadbeefdeadbeefdeadbeefdeadbeef0'
    keep('One.\nTwo.\n', { path: PATH, rev: GONE, number: 5 })
    const { handler, posts } = draftApi('Uno.\r\nDos.\r\n') // v3: the newest version
    mockApi(handler)
    renderApp(draftUrl())
    await screen.findByLabelText('Diff summary')
    expect(screen.getByTestId('draft-side-header').textContent).toBe('Draft · base v5 is no longer on the main line')
    expect(posts.map((p) => (p.body as { right: unknown }).right)).toEqual([{ path: PATH, text: 'One.\r\nTwo.\r\n' }])
  })

  it('keeps a “not in this browser” draft option for a DRAFT side this browser has no draft for', async () => {
    const { handler } = draftApi()
    mockApi(handler)
    renderApp(draftUrl())
    const right = await screen.findByRole('combobox', { name: 'Right version' })
    await waitFor(() => expect(right).toBeEnabled())
    const option = within(right).getByRole('option', { name: 'Draft · not in this browser' }) as HTMLOptionElement
    expect(option.value).toBe('DRAFT')
    expect(option.selected).toBe(true)
    // the left side may not take a second draft
    expect(within(screen.getByRole('combobox', { name: 'Left version' })).queryByRole('option', { name: /^Draft/ })).toBeNull()
  })
})
