import { fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  OTHER_PATH,
  OTHER_V1,
  PATH,
  REPO_ID,
  SHA_NOW,
  V2,
  V3,
  diff,
  otherVersions,
  prompts,
  repo,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, mockApi, renderApp } from '@/test/render'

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
