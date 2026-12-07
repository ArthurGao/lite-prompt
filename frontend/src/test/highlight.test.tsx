import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { HINT_KEY } from '@/lib/hint'
import {
  CODE_ID,
  CODE_PATH,
  PATH,
  REPO_ID,
  SHA_NOW,
  codeContent,
  codeVersions,
  assistInfo,
  content,
  mixedPrompts,
  repo,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
})

/** The repo page's API: prompt files and code prompts (one uncertain). */
const api: ApiHandler = (url) => {
  const base = `/api/repos/${REPO_ID}`
  const id = url.searchParams.get('path') ?? ''
  const rev = url.searchParams.get('rev') ?? ''
  switch (url.pathname) {
    case base:
      return { body: repo }
    case `${base}/prompts`:
      return { body: mixedPrompts }
    case `${base}/versions`:
      if (id === PATH) return { body: versions }
      return id === CODE_ID ? { body: codeVersions(id, CODE_PATH) } : undefined
    case `${base}/content`:
      return { body: id === PATH ? content(rev) : codeContent(rev) }
  }
  return undefined
}

const page = (query: string) => `/repos/${REPO_ID}?at=${SHA_NOW}&${query}`

/** Every element carrying the highlight outline, by accessible name or text, sorted. */
function highlighted(className = 'hl'): string[] {
  return [...document.querySelectorAll(`.${className}`)]
    .map((el) => el.getAttribute('aria-label') ?? el.textContent ?? '')
    .sort()
}

async function versionsList() {
  const list = await screen.findByRole('list', { name: 'Versions' })
  await within(list).findByRole('button', { name: 'Left side: v1' })
  return list
}

/** `matchMedia` answering `prefers-reduced-motion: reduce`. */
function reduceMotion() {
  vi.stubGlobal(
    'matchMedia',
    vi.fn((query: string) => ({
      matches: query.includes('prefers-reduced-motion: reduce'),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    })),
  )
}

describe('highlight requests (hl)', () => {
  it('hl=lr outlines exactly the suggested L and R buttons, pulsing', async () => {
    mockApi(api)
    const { router } = renderApp(page(`path=${encodeURIComponent(PATH)}&hl=lr`))
    await versionsList()
    expect((router.state.location.search as Record<string, unknown>).hl).toBe('lr')
    // the two newest versions: the working copy on the right, v3 on the left
    expect(highlighted()).toEqual(['Left side: v3', 'Right side: WT'])
    expect(highlighted('hl-pulse')).toEqual(['Left side: v3', 'Right side: WT'])
    for (const el of document.querySelectorAll('.hl')) expect(el.tagName).toBe('BUTTON')
  })

  it('hl=lr on a code prompt picks its two commits', async () => {
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(CODE_ID)}&hl=lr`))
    await versionsList()
    expect(highlighted()).toEqual(['Left side: v1', 'Right side: v2'])
  })

  it('hl=compare outlines the compare link', async () => {
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}&hl=compare`))
    const link = await screen.findByRole('link', { name: 'Compare v3 → WT' })
    expect(link).toHaveClass('hl')
    expect(highlighted()).toHaveLength(1)
  })

  it('hl=uncertain outlines the "Show uncertain" toggle', async () => {
    mockApi(api)
    renderApp(page('hl=uncertain'))
    const toggle = await screen.findByRole('button', { name: 'Show uncertain (1)' })
    expect(toggle).toHaveClass('hl')
    expect(highlighted()).toEqual(['Show uncertain (1)'])
  })

  it('hl=code outlines the selected code prompt row; hl=prompts and hl=versions the panes', async () => {
    mockApi(api)
    const first = renderApp(page(`path=${encodeURIComponent(CODE_ID)}&hl=code`))
    await versionsList()
    const row = screen.getByRole('link', { name: /BuildPrompt\.systemPrompt, line 42/ })
    expect(row).toHaveClass('hl')
    expect(document.querySelectorAll('.hl')).toHaveLength(1)
    first.unmount()

    renderApp(page('hl=prompts'))
    const nav = await screen.findByRole('navigation', { name: 'Prompts' })
    expect(nav).toHaveClass('hl')
    expect(document.querySelectorAll('.hl')).toHaveLength(1)
  })

  it('hl=versions outlines the versions pane', async () => {
    mockApi(api)
    renderApp(page('hl=versions'))
    await versionsList()
    expect(screen.getByRole('region', { name: 'Versions' })).toHaveClass('hl')
    expect(document.querySelectorAll('.hl')).toHaveLength(1)
  })

  it('hl=edit outlines the Edit link; hl=newdraft the New draft button', async () => {
    mockApi(api)
    const first = renderApp(page(`path=${encodeURIComponent(PATH)}&hl=edit`))
    const edit = await screen.findByRole('link', { name: 'Edit' })
    expect(edit).toHaveClass('hl')
    expect(highlighted()).toEqual(['Edit'])
    first.unmount()

    renderApp(page('hl=newdraft'))
    await versionsList()
    expect(screen.getByRole('button', { name: 'New draft' })).toHaveClass('hl')
    expect(highlighted()).toEqual(['New draft'])
  })

  it('hl=assist outlines the Assistant tab beside the text', async () => {
    const info = assistInfo(false)
    mockApi((url) => (url.pathname === '/api/info' ? { body: info } : api(url)))
    renderApp(page(`path=${encodeURIComponent(PATH)}&hl=assist`))
    const tab = await screen.findByRole('button', { name: 'Assistant' })
    expect(tab).toHaveClass('hl')
    expect(highlighted()).toEqual(['Assistant'])
  })

  it('hl=assist outlines the open panel when the tab is already open', async () => {
    const info = assistInfo(false)
    mockApi((url) => (url.pathname === '/api/info' ? { body: info } : api(url)))
    const { router } = renderApp(page(`path=${encodeURIComponent(PATH)}`))
    fireEvent.click(await screen.findByRole('button', { name: 'Assistant' }))
    const panel = screen.getByRole('complementary', { name: 'Assistant' })
    await act(() =>
      router.navigate({
        to: '/repos/$repoId',
        params: { repoId: REPO_ID },
        search: { at: SHA_NOW, path: PATH, hl: 'assist' },
      }),
    )
    expect(panel).toHaveClass('hl')
    expect(highlighted()).toEqual(['Assistant'])
  })

  it('clears after a click anywhere, and after a key press', async () => {
    mockApi(api)
    const first = renderApp(page('hl=uncertain'))
    const toggle = await screen.findByRole('button', { name: 'Show uncertain (1)' })
    expect(toggle).toHaveClass('hl')
    fireEvent.click(document.body)
    await waitFor(() => expect(toggle).not.toHaveClass('hl'))
    expect(highlighted()).toEqual([])
    first.unmount()

    renderApp(page('hl=uncertain'))
    const again = await screen.findByRole('button', { name: 'Show uncertain (1)' })
    expect(again).toHaveClass('hl')
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(again).not.toHaveClass('hl'))
  })

  it('after the L / R buttons, a click moves the highlight to the compare link', async () => {
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}&hl=lr`))
    await versionsList()
    fireEvent.click(screen.getByRole('button', { name: 'Left side: v2' }))
    const link = await screen.findByRole('link', { name: 'Compare v2 → WT' })
    await waitFor(() => expect(link).toHaveClass('hl'))
    expect(highlighted()).toHaveLength(1)
    fireEvent.click(document.body)
    await waitFor(() => expect(highlighted()).toEqual([]))
  })

  it('choosing another prompt drops the request: no highlight left behind', async () => {
    mockApi(api)
    const { router } = renderApp(page(`path=${encodeURIComponent(PATH)}&hl=lr`))
    await versionsList()
    fireEvent.click(screen.getByRole('button', { name: 'Left side: v2' })) // lr → compare
    await waitFor(() => expect(highlighted()).toEqual(['Compare v2 → WT']))
    fireEvent.click(screen.getByRole('link', { name: /BuildPrompt\.systemPrompt, line 42/ }))
    await waitFor(() => expect((router.state.location.search as Record<string, unknown>).path).toBe(CODE_ID))
    expect((router.state.location.search as Record<string, unknown>).hl).toBeUndefined()
    await screen.findByRole('link', { name: 'Compare v1 → v2' })
    expect(document.querySelectorAll('.hl, .hl-pulse')).toHaveLength(0)
  })

  it('with reduced motion the outline stays but nothing pulses', async () => {
    reduceMotion()
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}&hl=lr`))
    await versionsList()
    expect(highlighted()).toEqual(['Left side: v3', 'Right side: WT'])
    expect(document.querySelectorAll('.hl-pulse')).toHaveLength(0)
  })

  it('ignores an unknown hl value', async () => {
    mockApi(api)
    const { router } = renderApp(page(`path=${encodeURIComponent(PATH)}&hl=everything`))
    await versionsList()
    expect((router.state.location.search as Record<string, unknown>).hl).toBeUndefined()
    expect(document.querySelectorAll('.hl, .hl-pulse')).toHaveLength(0)
  })
})

describe('first-visit hint', () => {
  it('shows, flashes the two newest versions L / R, and dismissing it sets the flag', async () => {
    localStorage.removeItem(HINT_KEY)
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}`))
    const hint = await screen.findByRole('note', { name: 'Hint' })
    expect(hint).toHaveTextContent('New here? Press L on one version and R on another, then Compare.')
    expect(within(hint).getByRole('link', { name: 'How to use →' })).toHaveAttribute('href', '/guide')
    await versionsList()
    // a flash only: pulses, no outline that stays
    expect(highlighted('hl-pulse')).toEqual(['Left side: v3', 'Right side: WT'])
    expect(highlighted()).toEqual([])

    fireEvent.click(within(hint).getByRole('button', { name: 'Dismiss the hint' }))
    await waitFor(() => expect(screen.queryByRole('note', { name: 'Hint' })).toBeNull())
    expect(localStorage.getItem(HINT_KEY)).toBe('1')
    expect(document.querySelectorAll('.hl-pulse')).toHaveLength(0)
  })

  it('is not shown once dismissed', async () => {
    expect(localStorage.getItem(HINT_KEY)).toBe('1') // seeded by the test setup
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}`))
    await versionsList()
    expect(screen.queryByRole('note', { name: 'Hint' })).toBeNull()
    expect(document.querySelectorAll('.hl-pulse')).toHaveLength(0)
  })

  it('with reduced motion the hint shows but nothing flashes', async () => {
    localStorage.removeItem(HINT_KEY)
    reduceMotion()
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}`))
    await screen.findByRole('note', { name: 'Hint' })
    await versionsList()
    expect(document.querySelectorAll('.hl, .hl-pulse')).toHaveLength(0)
  })

  it('still shows and dismisses when storage is unavailable', async () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new Error('denied')
      },
      setItem: () => {
        throw new Error('denied')
      },
    })
    mockApi(api)
    renderApp(page(`path=${encodeURIComponent(PATH)}`))
    const hint = await screen.findByRole('note', { name: 'Hint' })
    fireEvent.click(within(hint).getByRole('button', { name: 'Dismiss the hint' }))
    await waitFor(() => expect(screen.queryByRole('note', { name: 'Hint' })).toBeNull())
  })
})
