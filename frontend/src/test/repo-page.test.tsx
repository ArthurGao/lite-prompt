import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { vi } from 'vitest'
import { type Draft, draftKey, newDraftKey } from '@/lib/drafts'
import {
  PATH,
  REPO_ID,
  SHA_NOW,
  SHA_OLD,
  V1,
  V2,
  V3,
  content,
  diff,
  prompts,
  repo,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
})

/** A base sha no longer on the main line (e.g. after a force-push). */
const GONE = '5555555deadbeefdeadbeefdeadbeefdeadbeef0'

/** The fixture API: the repo's current snapshot is SHA_NOW; history answers for any `at`. */
function api(overrides: { content?: ApiHandler } = {}): ApiHandler {
  return (url) => {
    const base = `/api/repos/${REPO_ID}`
    const at = url.searchParams.get('at') ?? ''
    switch (url.pathname) {
      case base:
      case `${base}/refresh`: // POST: the repo after a refresh
        return { body: repo }
      case `${base}/prompts`:
        return { body: { ...prompts, at } }
      case `${base}/versions`:
        return url.searchParams.get('path') === PATH ? { body: { ...versions, at } } : undefined
      case `${base}/content`:
        return overrides.content?.(url) ?? { body: content(url.searchParams.get('rev') ?? '') }
    }
    return undefined
  }
}

function search(router: ReturnType<typeof renderApp>['router']) {
  return router.state.location.search as Record<string, unknown>
}

function requested(fetchMock: ReturnType<typeof mockApi>, pathname: string): URL[] {
  return fetchMock.mock.calls
    .map(([request]) => new URL(request.url))
    .filter((url) => url.pathname === pathname)
}

describe('repo page snapshot', () => {
  it('writes the current snapshot into the URL and uses it for every history call', async () => {
    const fetchMock = mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}`)
    await screen.findByRole('heading', { name: PATH })
    expect(search(router).at).toBe(SHA_NOW)
    const history = ['prompts', 'versions', 'content'].flatMap((p) =>
      requested(fetchMock, `/api/repos/${REPO_ID}/${p}`),
    )
    expect(history.length).toBe(3)
    expect(new Set(history.map((u) => u.searchParams.get('at')))).toEqual(new Set([SHA_NOW]))
  })

  it('keeps reading the URL snapshot and says the ref moved until refresh', async () => {
    const fetchMock = mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_OLD}`)
    const notice = await screen.findByText(/Ref moved/)
    expect(notice.textContent).toBe('Ref moved — main is now a1b2c3d; this page still shows 9f8e7d6.')
    await screen.findByRole('heading', { name: PATH })
    const ats = requested(fetchMock, `/api/repos/${REPO_ID}/prompts`).map((u) =>
      u.searchParams.get('at'),
    )
    expect(ats).toEqual([SHA_OLD])

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => expect(search(router).at).toBe(SHA_NOW))
    expect(screen.queryByText(/Ref moved/)).toBeNull()
  })

  it('refresh asks the API to refresh (fetching GitHub sources) and moves to its snapshot', async () => {
    const MID = 'cccccccccccccccccccccccccccccccccccccccc'
    const fixtures = api()
    const fetchMock = mockApi((url) => {
      if (url.pathname === `/api/repos/${REPO_ID}`) return { body: { ...repo, sha: MID } }
      if (url.pathname === `/api/repos/${REPO_ID}/refresh`) return { body: { ...repo, sha: SHA_NOW } }
      return fixtures(url)
    })
    document.head.insertAdjacentHTML('beforeend', '<meta name="lite-prompt-token" content="tok-123">')
    try {
      const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_OLD}`)
      expect((await screen.findByText(/Ref moved/)).textContent).toContain('main is now ccccccc')
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
      await waitFor(() => expect(search(router).at).toBe(SHA_NOW))
      expect(screen.queryByText(/Ref moved/)).toBeNull()
      const posts = fetchMock.mock.calls
        .map(([request]) => request as Request)
        .filter((r) => r.method === 'POST')
      expect(posts.map((r) => new URL(r.url).pathname)).toEqual([`/api/repos/${REPO_ID}/refresh`])
      expect(posts[0]?.headers.get('x-lite-prompt-token')).toBe('tok-123')
    } finally {
      document.head.querySelector('meta[name="lite-prompt-token"]')?.remove()
    }
  })

  it('says why a refresh failed and keeps the page', async () => {
    const fixtures = api()
    mockApi((url) =>
      url.pathname === `/api/repos/${REPO_ID}/refresh`
        ? { status: 502, body: { error: { code: 'fetch_failed', message: 'repository not found or no access' } } }
        : fixtures(url),
    )
    renderApp(`/repos/${REPO_ID}?at=${SHA_OLD}`)
    await screen.findByText(/Ref moved/)
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('Refresh failed: repository not found or no access')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: PATH })).toBeInTheDocument()
  })

  it('shows no ref-moved notice when the URL names the current snapshot', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    expect(screen.queryByText(/Ref moved/)).toBeNull()
  })
})

describe('repo page panes', () => {
  it('shows the newest version with its estimate and variables', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    expect(screen.getByText('modified in working copy')).toBeInTheDocument()
    expect((await screen.findByTestId('tokens')).textContent).toBe('≈ 412 tokens (o200k)')
    expect(screen.getByLabelText('Template variables')).toHaveTextContent('varsquestion')
    expect(screen.getByLabelText(`Text of ${PATH}`)).toHaveTextContent('1You answer questions.')
  })

  it('marks a tag that differs from its version distinctly', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const differs = await screen.findByLabelText('tag v0.9.0 differs from v3')
    expect(differs).toHaveAttribute('data-differs', 'true')
    expect(differs.textContent).toBe('v0.9.0 ≠')
    const versionList = screen.getByRole('list', { name: 'Versions' })
    expect(within(versionList).getByText('v0.8.0')).not.toHaveAttribute('data-differs')
  })

  it('turns two L / R picks into a compare URL with both revs', async () => {
    mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    fireEvent.click(screen.getByRole('button', { name: 'Left side: v1' }))
    fireEvent.click(screen.getByRole('button', { name: 'Right side: v3' }))
    await waitFor(() => expect(search(router)).toMatchObject({ left: V1, right: V3 }))
    expect(screen.getByRole('button', { name: 'Left side: v1' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Right side: v3' })).toHaveAttribute('aria-pressed', 'true')

    const compare = screen.getByRole('link', { name: /^Compare/ })
    expect(compare.textContent).toBe('Compare v1 → v3')
    const href = new URL(compare.getAttribute('href') ?? '', 'http://x')
    expect(href.pathname).toBe(`/repos/${REPO_ID}/compare`)
    expect(Object.fromEntries(href.searchParams)).toEqual({
      at: SHA_NOW,
      left_path: PATH,
      left_rev: V1,
      right_path: PATH,
      right_rev: V3,
      view: 'split',
      full: '0',
    })
  })

  it('defaults the compare to the previous version vs the selected one', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(PATH)}&rev=${V3}`)
    const compare = await screen.findByRole('link', { name: /^Compare/ })
    expect(compare.textContent).toBe('Compare v2 → v3')
  })

  it('moves between versions with J and K', async () => {
    mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&rev=${V3}`)
    await screen.findByRole('heading', { name: PATH })
    act(() => {
      fireEvent.keyDown(window, { key: 'j' })
    })
    await waitFor(() => expect(search(router).rev).toBe(V2))
    act(() => {
      fireEvent.keyDown(window, { key: 'k' })
    })
    await waitFor(() => expect(search(router).rev).toBe(V3))
  })

  it('shows a binary version as a message in the content pane', async () => {
    mockApi(
      api({
        content: () => ({
          status: 422,
          body: { error: { code: 'not_text', message: 'binary content' } },
        }),
      }),
    )
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&rev=${V2}`)
    const version = await screen.findByRole('region', { name: 'Version' })
    expect(
      await within(version).findByText('This version is not text, so there is nothing to show.'),
    ).toHaveAttribute('data-code', 'not_text')
    expect(within(version).queryByRole('alert')).toBeNull()
  })

  it('filters the prompt list by path', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await screen.findByRole('navigation', { name: 'Prompts' })
    await within(nav).findByText('answer_system.j2')
    fireEvent.change(within(nav).getByRole('searchbox'), { target: { value: 'route' } })
    expect(within(nav).getAllByRole('link').map((a) => a.getAttribute('title'))).toEqual([
      'prompts/route_user.j2',
    ])
  })

  it('shows an API failure with its message', async () => {
    mockApi((url) =>
      url.pathname === `/api/repos/${REPO_ID}`
        ? { body: repo }
        : { status: 500, body: { error: { code: 'git_error', message: 'fatal: bad object' } } },
    )
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await screen.findByRole('navigation', { name: 'Prompts' })
    expect((await within(nav).findByRole('alert')).textContent).toBe(
      'Cannot load prompts: fatal: bad object',
    )
  })
})

describe('Draft row', () => {
  const at = '2026-12-07T10:00:00Z'
  const DRAFT_TEXT = 'You answer in one line.\n{{ question }}\n'
  const keep = (base: Draft['base']) =>
    localStorage.setItem(draftKey(repo, PATH), JSON.stringify({ text: DRAFT_TEXT, base, created: at, updated: at }))

  beforeEach(() => {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith('lite-prompt:draft:')) localStorage.removeItem(key)
    }
  })

  function rows(): HTMLElement[] {
    return within(screen.getByRole('list', { name: 'Versions' })).getAllByRole('listitem')
  }

  it('is absent while the prompt has no draft in this browser', async () => {
    // a new-prompt draft is never a row (design §21.6)
    localStorage.setItem(
      newDraftKey(repo, PATH),
      JSON.stringify({ text: 'x', base: null, created: at, updated: at }),
    )
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    expect(rows().map((row) => row.textContent?.slice(0, 2))).toEqual(['WT', 'v3', 'v2', 'v1'])
    expect(screen.queryByRole('button', { name: 'Left side: Draft' })).toBeNull()
  })

  it.each([
    [{ path: PATH, rev: V2, number: 2 }, 'based on v2 · 2222222'],
    [{ path: PATH, rev: 'WORKTREE', number: null }, 'based on working copy'],
    [{ path: PATH, rev: GONE, number: 5 }, 'base v5 is no longer on the main line'],
  ])('sits above the working copy and says what it is based on (%j)', async (base, says) => {
    keep(base)
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    const [draft, ...versionRows] = rows()
    expect(versionRows.map((row) => row.textContent?.slice(0, 2))).toEqual(['WT', 'v3', 'v2', 'v1'])
    const open = within(draft!).getByRole('link', { name: 'Draft' })
    expect(open).toHaveAttribute('title', 'Draft — only in this browser, not in git')
    const href = new URL(open.getAttribute('href') ?? '', 'http://x')
    expect(href.pathname).toBe(`/repos/${REPO_ID}/draft`)
    expect(Object.fromEntries(href.searchParams)).toEqual({ at: SHA_NOW, path: PATH })
    expect(within(draft!).getByTestId('draft-base').textContent).toBe(says)
  })

  it('picks L = v1, R = Draft and compares them with the draft text', async () => {
    keep({ path: PATH, rev: V3, number: 3 })
    const fixtures = api()
    const posts: { path: string; body: unknown }[] = []
    mockApi(async (url, request) => {
      if (request.method === 'POST') {
        posts.push({ path: url.pathname, body: await request.clone().json() })
        if (url.pathname === `/api/repos/${REPO_ID}/draft/diff`) {
          return { body: { ...diff, left: { path: PATH, rev: V1 }, right: { path: PATH, draft: true } } }
        }
        return undefined
      }
      return fixtures(url)
    })
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    fireEvent.click(screen.getByRole('button', { name: 'Left side: v1' }))
    fireEvent.click(screen.getByRole('button', { name: 'Right side: Draft' }))
    await waitFor(() => expect(search(router)).toMatchObject({ left: V1, right: 'DRAFT' }))
    expect(screen.getByRole('button', { name: 'Right side: Draft' })).toHaveAttribute('aria-pressed', 'true')

    const compare = screen.getByRole('link', { name: /^Compare/ })
    expect(compare.textContent).toBe('Compare v1 → Draft')
    fireEvent.click(compare)
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/compare`))
    expect((await screen.findByLabelText('Diff summary')).textContent).toMatch(/^v1 1111111 → Draft/)
    expect(posts).toEqual([
      {
        path: `/api/repos/${REPO_ID}/draft/diff`,
        body: { at: SHA_NOW, left: { path: PATH, rev: V1 }, right: { path: PATH, text: DRAFT_TEXT } },
      },
    ])
  })

  it('keeps one draft side: picking Draft on the other side moves it there', async () => {
    keep({ path: PATH, rev: V3, number: 3 })
    mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&left=${V1}&right=${V3}`)
    await screen.findByRole('heading', { name: PATH })
    fireEvent.click(screen.getByRole('button', { name: 'Left side: Draft' }))
    await waitFor(() => expect(search(router)).toMatchObject({ left: 'DRAFT', right: V3 }))
    fireEvent.click(screen.getByRole('button', { name: 'Right side: Draft' }))
    // the draft leaves the left side, which takes the right side's earlier pick
    await waitFor(() => expect(search(router)).toMatchObject({ left: V3, right: 'DRAFT' }))
    expect(screen.getByRole('button', { name: 'Left side: Draft' })).toHaveAttribute('aria-pressed', 'false')
    expect(screen.getByRole('button', { name: 'Right side: Draft' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('link', { name: /^Compare/ }).textContent).toBe('Compare v3 → Draft')
  })

  it('says the draft lives in another browser when a DRAFT side is picked and this browser has none', async () => {
    mockApi(api())
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(PATH)}&left=DRAFT&right=${V3}`)
    await screen.findByRole('heading', { name: PATH })
    const pane = screen.getByRole('region', { name: 'Versions' })
    expect(within(pane).getByText(/this draft lives in another browser/).textContent).toBe(
      'Not here: this draft lives in another browser. Drafts are kept only in the browser they were written in.',
    )
    expect(within(pane).queryByRole('link', { name: /^Compare/ })).toBeNull()
  })
})
