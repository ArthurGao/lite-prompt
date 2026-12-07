import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { AppInfo, PromptList, RepoSummary } from '@/client/types.gen'
import {
  CODE_ID,
  PATH,
  REPO_ID,
  SHA_NOW,
  closedInfo,
  codeSystem,
  codeUncertain,
  content,
  localInfo,
  mixedPrompts,
  otherVisitorRepo,
  prompts,
  repo,
  servedInfo,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
})

/** The guide's API: `info`, the repo list (first = the demo repo) and the demo repo's pages. */
function api(
  { info = servedInfo, repos = [repo, otherVisitorRepo], list = mixedPrompts }: {
    info?: AppInfo
    repos?: RepoSummary[]
    list?: PromptList
  } = {},
): ApiHandler {
  return (url) => {
    const base = `/api/repos/${REPO_ID}`
    switch (url.pathname) {
      case '/api/info':
        return { body: info }
      case '/api/repos':
        return { body: repos }
      case base:
        return { body: repo }
      case `${base}/prompts`:
        return { body: list }
      case `${base}/versions`:
        return url.searchParams.get('path') === PATH ? { body: versions } : undefined
      case `${base}/content`:
        return { body: content(url.searchParams.get('rev') ?? '') }
    }
    return undefined
  }
}

/** The search params of a "Show me" link, read from its href. */
async function showMe(name: RegExp): Promise<{ pathname: string; search: URLSearchParams }> {
  const link = await screen.findByRole('link', { name })
  const url = new URL(link.getAttribute('href') ?? '', 'http://viewer.test')
  return { pathname: url.pathname, search: url.searchParams }
}

describe('guide page', () => {
  it('renders its five steps in order', async () => {
    mockApi(api())
    renderApp('/guide')
    expect(await screen.findByRole('heading', { level: 1, name: 'How to use lite-prompt' })).toBeInTheDocument()
    expect(screen.getAllByRole('heading', { level: 2 }).map((h) => h.textContent)).toEqual([
      '1. Open a repository',
      '2. The prompts pane',
      '3. Versions',
      '4. Compare two versions',
      '5. Keys',
    ])
  })

  it('is linked from the header of the repo page', async () => {
    mockApi(api())
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    await screen.findByRole('heading', { name: PATH })
    const banner = screen.getByRole('banner')
    fireEvent.click(within(banner).getByRole('link', { name: 'How to use' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/guide'))
    expect(await screen.findByRole('heading', { level: 2, name: '5. Keys' })).toBeInTheDocument()
  })

  it('"Show me" links open the first listed repo at a code prompt with two versions', async () => {
    mockApi(api())
    renderApp('/guide')
    const expected: [RegExp, string][] = [
      [/^Show me: the prompts pane$/, 'code'],
      [/^Show me: the versions$/, 'versions'],
      [/^Show me: the L and R buttons$/, 'lr'],
      [/^Show me: the keys$/, 'versions'],
    ]
    for (const [name, hl] of expected) {
      const { pathname, search } = await showMe(name)
      expect(pathname).toBe(`/repos/${REPO_ID}`)
      expect(search.get('at')).toBe(repo.sha)
      expect(search.get('hl')).toBe(hl)
      expect(search.get('path')).toBe(CODE_ID)
    }
    const open = await showMe(/^Show me: open demo-rag$/)
    expect(open.pathname).toBe(`/repos/${REPO_ID}`)
    expect(open.search.get('hl')).toBe('prompts')
    // the demo repo has an uncertain prompt, so the toggle gets its own link
    expect((await showMe(/^Show me: the "Show uncertain" toggle$/)).search.get('hl')).toBe('uncertain')
  })

  it('falls back to any prompt with two versions and skips one-version code prompts', async () => {
    // one code prompt with a single version, one uncertain; the prompt file has three
    const list: PromptList = {
      ...prompts,
      prompts: [prompts.prompts[1]!, { ...codeSystem, versions: 1 }, codeUncertain, prompts.prompts[0]!],
    }
    mockApi(api({ list }))
    renderApp('/guide')
    const lr = await showMe(/^Show me: the L and R buttons$/)
    expect(lr.search.get('path')).toBe(PATH)
    // step 2 still points at a code prompt, the one that is listed
    const pane = await showMe(/^Show me: the prompts pane$/)
    expect(pane.search.get('hl')).toBe('code')
    expect(pane.search.get('path')).toBe(CODE_ID)
  })

  it('without code prompts, step 2 highlights the prompts pane and has no uncertain link', async () => {
    mockApi(api({ list: prompts }))
    renderApp('/guide')
    const pane = await showMe(/^Show me: the prompts pane$/)
    expect(pane.search.get('hl')).toBe('prompts')
    expect(pane.search.get('path')).toBeNull()
    expect(screen.queryByRole('link', { name: /Show uncertain/ })).toBeNull()
  })

  it('explains the open box and its limits when the API allows opening', async () => {
    mockApi(api({ info: servedInfo }))
    renderApp('/guide')
    const step = await screen.findByRole('region', { name: '1. Open a repository' })
    await waitFor(() => expect(step).toHaveTextContent('type a public GitHub repository'))
    expect(step).toHaveTextContent(
      'Limits here: public repositories only (a private one is not found), up to 300 MB, a clone is stopped after 2 minutes, 10 opens per hour from one address, and at most 20 opened repositories are kept',
    )
  })

  it('local mode also mentions a local path; a closed viewer offers only its list', async () => {
    mockApi(api({ info: localInfo }))
    const first = renderApp('/guide')
    const step = await screen.findByRole('region', { name: '1. Open a repository' })
    await waitFor(() => expect(step).toHaveTextContent('or a path on this computer'))
    expect(step).not.toHaveTextContent('Limits here')
    first.unmount()

    mockApi(api({ info: closedInfo }))
    renderApp('/guide')
    const closed = await screen.findByRole('region', { name: '1. Open a repository' })
    await waitFor(() => expect(closed).toHaveTextContent('This viewer shows a fixed set of repositories'))
    expect(closed).not.toHaveTextContent('GitHub')
  })

  it('without any repository the steps show no "Show me" links', async () => {
    mockApi(api({ repos: [] }))
    renderApp('/guide')
    expect(await screen.findByText(/No repository is listed yet/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Show me/ })).toBeNull()
  })
})
