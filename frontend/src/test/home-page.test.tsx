import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AppInfo, ErrorBody, RepoSummary } from '@/client/types.gen'
import {
  VISITOR_ID,
  VISITOR_SHA,
  closedInfo,
  localInfo,
  otherVisitorRepo,
  repo,
  servedInfo,
  visitorRepo,
} from '@/test/fixtures'
import { type Reply, type RequestHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
  document.head.querySelector('meta[name="lite-prompt-token"]')?.remove()
})

/** The home page's API: `info`, the repo list, and POST /api/repos answered by `open`. */
function api(
  info: AppInfo,
  repos: RepoSummary[] = [repo],
  open: () => Reply | Promise<Reply> = () => ({ body: visitorRepo }),
): RequestHandler {
  return (url, request) => {
    if (url.pathname === '/api/info') return { body: info }
    if (url.pathname === '/api/repos') return request.method === 'POST' ? open() : { body: repos }
    return undefined
  }
}

function posts(fetchMock: ReturnType<typeof mockApi>): Request[] {
  return fetchMock.mock.calls.map(([request]) => request).filter((r) => r.method === 'POST')
}

function gets(fetchMock: ReturnType<typeof mockApi>, pathname: string): number {
  return fetchMock.mock.calls.filter(
    ([request]) => request.method === 'GET' && new URL(request.url).pathname === pathname,
  ).length
}

/** A reply the test releases when it wants: the clone "runs" until then. */
function held() {
  let release: (reply: Reply) => void = () => {}
  const reply = new Promise<Reply>((resolve) => {
    release = resolve
  })
  return { reply, release }
}

const box = () => screen.findByRole('textbox', { name: 'Repository to open' })

describe('home page open box', () => {
  it('is shown when the viewer can open repos; local mode also takes a local path', async () => {
    mockApi(api(localInfo))
    renderApp('/')
    expect(await box()).toHaveAttribute('placeholder', 'owner/repo, a GitHub URL or a local path')
    expect(screen.getByRole('button', { name: 'Open' })).toBeInTheDocument()
    expect(screen.queryByText(/Public repositories only/)).toBeNull()
  })

  it('takes only GitHub sources in served mode and states the limits in one line', async () => {
    mockApi(api(servedInfo))
    renderApp('/')
    expect(await box()).toHaveAttribute('placeholder', 'owner/repo or a GitHub URL')
    expect(screen.getByText(/^Public repositories only/)).toHaveTextContent(
      /^Public repositories only · up to 300 MB · clones over 2 min are stopped$/,
    )
  })

  it('is absent when the viewer cannot open repos; the list looks as before', async () => {
    mockApi(api(closedInfo))
    renderApp('/')
    await screen.findByRole('link', { name: 'demo-rag' })
    // the info answer has arrived too: nothing renders from it
    await waitFor(() => expect(screen.queryByRole('textbox')).toBeNull())
    expect(screen.queryByRole('button', { name: 'Open' })).toBeNull()
    expect(screen.getByRole('heading', { name: 'Repositories' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Recently opened' })).toBeNull()
  })

  it('sends the trimmed source with the write token, says it is cloning, then opens the repo', async () => {
    const meta = document.createElement('meta')
    meta.name = 'lite-prompt-token'
    meta.content = 'page-token-1'
    document.head.append(meta)
    const clone = held()
    const fetchMock = mockApi(api(servedInfo, [repo], () => clone.reply))
    const { router, queryClient } = renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: '  example-org/support-bot \n' } })
    fireEvent.submit(input.closest('form')!)

    const status = screen.getByRole('status')
    await waitFor(() =>
      expect(status).toHaveTextContent(
        /^Cloning example-org\/support-bot… this can take up to 2 minutes$/,
      ),
    )
    expect(input).toHaveAccessibleDescription(
      `${status.textContent} Public repositories only · up to 300 MB · clones over 2 min are stopped`,
    )
    expect(input).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Open' })).toBeDisabled()
    const [request] = posts(fetchMock)
    expect(posts(fetchMock)).toHaveLength(1)
    expect(new URL(request!.url).pathname).toBe('/api/repos')
    expect(await request!.clone().json()).toEqual({ source: 'example-org/support-bot' })
    expect(request!.headers.get('X-Lite-Prompt-Token')).toBe('page-token-1')
    const listsBefore = gets(fetchMock, '/api/repos')

    clone.release({ body: visitorRepo })
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${VISITOR_ID}`))
    expect((router.state.location.search as { at?: string }).at).toBe(VISITOR_SHA)
    // the repo list is stale now, read again when home shows next, not as the page moves away
    expect(queryClient.getQueryState(['repos'])?.isInvalidated).toBe(true)
    expect(gets(fetchMock, '/api/repos')).toBe(listsBefore)
  })

  it('sends no write token when the page has none (the Vercel page: credential only)', async () => {
    const fetchMock = mockApi(api(servedInfo))
    renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: 'example-org/support-bot' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(posts(fetchMock)).toHaveLength(1))
    expect(posts(fetchMock)[0]!.headers.has('X-Lite-Prompt-Token')).toBe(false)
  })

  it('submits on Enter: the input and the Open button share a form', async () => {
    // jsdom has no implicit submission; the e2e spec presses Enter in a real browser
    mockApi(api(localInfo))
    renderApp('/')
    const input = (await box()) as HTMLInputElement
    const button = screen.getByRole('button', { name: 'Open' }) as HTMLButtonElement
    expect(button.type).toBe('submit')
    expect(input.form).not.toBeNull()
    expect(button.form).toBe(input.form)
  })

  it('in local mode names no time limit and does not guess whether the text is a path', async () => {
    const clone = held()
    mockApi(api(localInfo, [repo], () => clone.reply))
    renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: 'example-org/support-bot' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent(
        /^Opening example-org\/support-bot… a GitHub clone can take a few minutes$/,
      ),
    )
    clone.release({ status: 400, body: { error: { code: 'bad_request', message: 'x' } } })
    await waitFor(() => expect(input).toBeEnabled())

    const second = held()
    mockApi(api(localInfo, [repo], () => second.reply))
    fireEvent.change(input, { target: { value: '~/code/other-prompts' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent(
        /^Opening ~\/code\/other-prompts… a GitHub clone can take a few minutes$/,
      ),
    )
    second.release({ body: visitorRepo })
  })

  it('does not send an empty source', async () => {
    const fetchMock = mockApi(api(localInfo))
    renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: '   ' } })
    expect(screen.getByRole('button', { name: 'Open' })).toBeDisabled()
    fireEvent.submit(input.closest('form')!)
    await screen.findByRole('link', { name: 'demo-rag' })
    expect(posts(fetchMock)).toHaveLength(0)
  })

  const failures: [string, number, string][] = [
    ['repo_unavailable', 404, 'Repository not found.'],
    ['repo_too_large', 413, 'Repository too large to open here.'],
    ['rate_limited', 429, 'Too many opens from your address; try again later.'],
    ['busy', 429, 'Another repository is being cloned; try again in a minute.'],
    ['git_timeout', 504, 'The clone took too long and was stopped.'],
    ['open_disabled', 405, 'Opening repositories is turned off on this viewer.'],
    ['bad_request', 400, 'Not a source this viewer can open.'],
    ['fetch_failed', 502, 'Could not open the repository.'],
  ]

  it.each(failures)('shows a %s error (%i) as text and keeps the input', async (code, status, lead) => {
    const message = `server says ${code} <b>as text</b>`
    const body: ErrorBody = { error: { code, message } }
    const clone = held()
    mockApi(api(servedInfo, [repo], () => clone.reply))
    renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: 'example-org/support-bot' } })
    fireEvent.submit(input.closest('form')!)
    await waitFor(() => expect(input).toBeDisabled())
    clone.release({ status, body })

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(`${lead} ${message}`)
    expect(alert.querySelector('b')).toBeNull()
    expect(input).toBeEnabled()
    expect(input).toHaveValue('example-org/support-bot')
    expect(screen.getByRole('status')).toHaveTextContent(/^$/)
    expect(input).toHaveAccessibleDescription(
      `${lead} ${message} Public repositories only · up to 300 MB · clones over 2 min are stopped`,
    )
  })

  it('says so when the API cannot be reached', async () => {
    mockApi(api(localInfo, [repo], () => Promise.reject(new TypeError('Failed to fetch'))))
    renderApp('/')
    const input = await box()
    fireEvent.change(input, { target: { value: 'example-org/support-bot' } })
    fireEvent.submit(input.closest('form')!)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not open the repository. Failed to fetch',
    )
    expect(input).toHaveValue('example-org/support-bot')
  })
})

describe('home page lists', () => {
  const listed = (name: string) =>
    within(screen.getByRole('region', { name })).getAllByRole('link').map((a) => a.textContent)

  it('lists pinned repos, then "Recently opened" with only the visitor repos', async () => {
    mockApi(api(servedInfo, [visitorRepo, repo, otherVisitorRepo]))
    renderApp('/')
    const recent = await screen.findByRole('region', { name: 'Recently opened' })
    const pinned = screen.getByRole('region', { name: 'Repositories' })
    expect(listed('Repositories')).toEqual(['demo-rag'])
    expect(listed('Recently opened')).toEqual(['support-bot', 'triage-flows'])
    expect(pinned.compareDocumentPosition(recent) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(within(recent).getByRole('link', { name: 'support-bot' })).toHaveAttribute(
      'href',
      `/repos/${VISITOR_ID}?at=${VISITOR_SHA}`,
    )
    expect(recent).toHaveTextContent('opened by visitors')
  })

  it('has no "Recently opened" section when every repo is pinned', async () => {
    mockApi(api(servedInfo, [repo, { ...repo, repo_id: 'b'.repeat(16), name: 'demo-two' }]))
    renderApp('/')
    await screen.findByRole('link', { name: 'demo-two' })
    expect(listed('Repositories')).toEqual(['demo-rag', 'demo-two'])
    expect(screen.queryByRole('region', { name: 'Recently opened' })).toBeNull()
  })

  it('treats a repo without `pinned` as pinned (an older API)', async () => {
    expect('pinned' in repo).toBe(false) // the repo page's fixture predates P8
    mockApi(api(closedInfo, [repo]))
    renderApp('/')
    await screen.findByRole('link', { name: 'demo-rag' })
    expect(listed('Repositories')).toEqual(['demo-rag'])
  })

  it('in local mode shows only the recent list when nothing is pinned, without the visitor note', async () => {
    mockApi(api(localInfo, [visitorRepo]))
    renderApp('/')
    const recent = await screen.findByRole('region', { name: 'Recently opened' })
    expect(listed('Recently opened')).toEqual(['support-bot'])
    expect(screen.queryByRole('region', { name: 'Repositories' })).toBeNull()
    expect(recent).not.toHaveTextContent('opened by visitors')
  })

  it('invites an open when nothing is open and the viewer can open repos', async () => {
    mockApi(api(localInfo, []))
    renderApp('/')
    expect(await screen.findByText(/^No repository open yet/)).toHaveTextContent(
      'No repository open yet — open one above.',
    )
  })
})
