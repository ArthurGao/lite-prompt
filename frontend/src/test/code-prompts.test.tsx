import { createHashHistory } from '@tanstack/react-router'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  C1,
  C2,
  CODE_ID,
  CODE_ID_2,
  CODE_PATH,
  MODEL_ID,
  PATH,
  PENDING_ID,
  PY_ID,
  PY_PATH,
  REPO_ID,
  SHA_NOW,
  UNCERTAIN_ID,
  codeContent,
  codeVersions,
  content,
  diff,
  mixedPrompts,
  repo,
  reviewedPrompts,
  versions,
} from '@/test/fixtures'
import { type ApiHandler, mockApi, renderApp } from '@/test/render'

afterEach(() => {
  vi.unstubAllGlobals()
})

const CODE_FILES: Record<string, string> = {
  [CODE_ID]: CODE_PATH,
  [CODE_ID_2]: CODE_PATH,
  [UNCERTAIN_ID]: CODE_PATH,
  [PY_ID]: PY_PATH,
  [MODEL_ID]: CODE_PATH,
  [PENDING_ID]: CODE_PATH,
}

/** The fixture API over a repo with prompt files and code prompts; `path` params carry ids. */
const api: ApiHandler = (url) => {
  const base = `/api/repos/${REPO_ID}`
  const id = url.searchParams.get('path') ?? ''
  switch (url.pathname) {
    case base:
      return { body: repo }
    case `${base}/prompts`:
      return { body: mixedPrompts }
    case `${base}/versions`:
      if (id === PATH) return { body: versions }
      return CODE_FILES[id] ? { body: codeVersions(id, CODE_FILES[id]) } : undefined
    case `${base}/content`: {
      const rev = url.searchParams.get('rev') ?? ''
      if (id === PATH) return { body: content(rev) }
      return CODE_FILES[id] ? { body: codeContent(rev) } : undefined
    }
    case `${base}/diff`:
      return { body: diff }
  }
  return undefined
}

function search(router: ReturnType<typeof renderApp>['router']) {
  return router.state.location.search as Record<string, unknown>
}

function requested(fetchMock: ReturnType<typeof mockApi>, endpoint: string): URLSearchParams[] {
  return fetchMock.mock.calls
    .map(([request]) => new URL(request.url))
    .filter((url) => url.pathname === `/api/repos/${REPO_ID}/${endpoint}`)
    .map((url) => url.searchParams)
}

async function promptsNav() {
  const nav = await screen.findByRole('navigation', { name: 'Prompts' })
  await within(nav).findByText('answer_system.j2')
  return nav
}

function linkTitles(scope: HTMLElement): (string | null)[] {
  return within(scope)
    .getAllByRole('link')
    .map((a) => a.getAttribute('title'))
}

describe('prompts pane with code prompts', () => {
  it('groups code prompts under their file and counts them', async () => {
    mockApi(api)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await promptsNav()
    expect(within(nav).getByText(/^Prompts ·/).textContent).toBe('Prompts · 5 (3 in code)')

    // prompt files stay one row each; a source file is a group with one row per code prompt
    expect(linkTitles(nav)).toEqual([
      PATH,
      'prompts/route_user.j2',
      'Ppm.DraftService.BuildPrompt.systemPrompt',
      'Ppm.DraftService.Summarise.userTemplate',
      'réviseur.SYSTEM_PROMPT',
    ])
    const group = within(nav).getByRole('list', { name: `Prompts in ${CODE_PATH}` })
    expect(within(group).getAllByRole('link').map((a) => a.textContent)).toEqual([
      'BuildPrompt.systemPromptL420.86static',
      'Summarise.userTemplateL880.91config',
    ])
    const named = within(group).getByRole('link', {
      name: 'Ppm.DraftService.BuildPrompt.systemPrompt, line 42, score 0.86, static',
    })
    expect(new URL(named.getAttribute('href') ?? '', 'http://x').searchParams.get('path')).toBe(CODE_ID)
    const header = within(nav).getByTestId(`group ${CODE_PATH}`)
    expect(header.textContent).toBe('DraftService.csC#src/Ppm')
    expect(within(nav).getByTestId(`group ${PY_PATH}`).textContent).toBe(
      'réviseur agent.pyPythonapp/agents',
    )
  })

  it('hides uncertain prompts until the toggle shows them, and keeps the toggle in the URL', async () => {
    mockApi(api)
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await promptsNav()
    const toggle = within(nav).getByRole('button', { name: 'Show uncertain (1)' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    expect(within(nav).queryByTitle('Ppm.DraftService.Labels.helpText')).toBeNull()

    fireEvent.click(toggle)
    await waitFor(() => expect(search(router).uncertain).toBe(1))
    const row = await within(nav).findByTitle('Ppm.DraftService.Labels.helpText')
    expect(row).toHaveAttribute('data-detected', 'uncertain')
    expect(row.textContent).toBe('Labels.helpTextL1200.52uncertain')
    expect(within(nav).getByRole('button', { name: 'Show uncertain (1)' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    expect(within(nav).getByText(/^Prompts ·/).textContent).toBe('Prompts · 6 (4 in code)')

    // choosing a prompt keeps the toggle on
    fireEvent.click(row)
    await waitFor(() => expect(search(router)).toMatchObject({ path: UNCERTAIN_ID, uncertain: 1 }))
  })

  it('filters by symbol and by id as well as by path', async () => {
    mockApi(api)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await promptsNav()
    const box = within(nav).getByRole('searchbox')
    fireEvent.change(box, { target: { value: 'summarise' } })
    expect(linkTitles(nav)).toEqual(['Ppm.DraftService.Summarise.userTemplate'])
    fireEvent.change(box, { target: { value: 'systemPrompt@2' } })
    expect(linkTitles(nav)).toEqual(['Ppm.DraftService.BuildPrompt.systemPrompt'])
    fireEvent.change(box, { target: { value: 'réviseur agent' } })
    expect(linkTitles(nav)).toEqual(['réviseur.SYSTEM_PROMPT'])
  })

  it('selects a code prompt by its id and asks the API with that id', async () => {
    const fetchMock = mockApi(api)
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await promptsNav()
    await screen.findByLabelText(`Text of ${PATH}`) // the default selection is the first prompt file
    fireEvent.click(within(nav).getByTitle('Ppm.DraftService.BuildPrompt.systemPrompt'))
    await waitFor(() => expect(search(router).path).toBe(CODE_ID))
    await screen.findByRole('heading', { name: 'Ppm.DraftService.BuildPrompt.systemPrompt' })
    expect(within(nav).getByTitle('Ppm.DraftService.BuildPrompt.systemPrompt')).toHaveAttribute(
      'aria-current',
      'page',
    )
    await waitFor(() => expect(requested(fetchMock, 'content').length).toBe(2))
    expect(requested(fetchMock, 'versions').map((p) => p.get('path'))).toEqual([PATH, CODE_ID])
    expect(requested(fetchMock, 'content').map((p) => [p.get('path'), p.get('rev')])).toEqual([
      [PATH, 'WORKTREE'],
      [CODE_ID, C2],
    ])
  })

  it('keeps a selected uncertain prompt in the list while the toggle is off', async () => {
    mockApi(api)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(UNCERTAIN_ID)}`)
    const nav = await promptsNav()
    expect(within(nav).getByTitle('Ppm.DraftService.Labels.helpText')).toHaveAttribute(
      'aria-current',
      'page',
    )
  })
})

describe('content of a code prompt', () => {
  it('shows symbol, place, reasons, marked placeholders and the code around it', async () => {
    mockApi(api)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(CODE_ID)}`)
    const pane = await screen.findByRole('region', { name: 'Version' })
    await within(pane).findByRole('heading', { name: 'Ppm.DraftService.BuildPrompt.systemPrompt' })
    expect(within(pane).getByTestId('code-place').textContent).toBe(
      'C#src/Ppm/DraftService.cs:420.86static',
    )
    const reasons = within(pane).getByRole('list', { name: 'Reasons' })
    expect(within(reasons).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'name: systemPrompt',
      'sink: SystemChatMessage',
      'template: {sourceDocument}',
    ])

    const text = await within(pane).findByLabelText('Text of Ppm.DraftService.BuildPrompt.systemPrompt')
    expect(Array.from(text.querySelectorAll('li')).map((li) => li.textContent)).toEqual([
      '1You draft replies for {sourceDocument}.',
      '2Cite {expr} once.',
    ])
    expect(
      Array.from(text.querySelectorAll('[data-placeholder]')).map((el) => el.textContent),
    ).toEqual(['{sourceDocument}', '{expr}'])

    const fold = within(pane).getByText('Code around it')
    expect(fold.closest('details')).not.toHaveAttribute('open')
    fireEvent.click(fold)
    const code = within(pane).getByRole('list', { name: 'Code around the string' })
    const rows = Array.from(code.querySelectorAll('li')).map((li) => [
      li.getAttribute('data-line'),
      li.querySelector('mark')?.textContent ?? null,
    ])
    expect(rows).toEqual([
      ['40', null],
      ['41', null],
      ['42', '        var systemPrompt = $"You draft replies for {doc.Source}." +'],
      ['43', '            $"Cite {Pick(doc)} once.";'],
      ['44', null],
      ['45', null],
    ])
    expect(code.querySelector('li')?.textContent).toBe('40    public string BuildPrompt(Doc doc)')
  })

  it('leaves the placeholders of a prompt file unmarked', async () => {
    mockApi(api)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const text = await screen.findByLabelText(`Text of ${PATH}`)
    expect(text.querySelectorAll('[data-placeholder]').length).toBe(0)
    expect(screen.queryByText('Code around it')).toBeNull()
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(PATH)
  })

  it('compares two versions of a code prompt by its id', async () => {
    mockApi(api)
    const { router } = renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(CODE_ID)}`)
    await screen.findByRole('heading', { name: 'Ppm.DraftService.BuildPrompt.systemPrompt' })
    const compare = await screen.findByRole('link', { name: /^Compare/ })
    expect(compare.textContent).toBe('Compare v1 → v2')
    const href = new URL(compare.getAttribute('href') ?? '', 'http://x')
    expect(Object.fromEntries(href.searchParams)).toMatchObject({
      left_path: CODE_ID,
      left_rev: C1,
      right_path: CODE_ID,
      right_rev: C2,
    })
    expect(search(router).path).toBe(CODE_ID)
  })
})

describe('compare with code prompts', () => {
  const compareUrl = (left: string, right: string) =>
    `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${encodeURIComponent(left)}&left_rev=${C1}` +
    `&right_path=${encodeURIComponent(right)}&right_rev=${C2}`

  it('lists code prompts by symbol, grouped by file, in the side pickers', async () => {
    mockApi(api)
    renderApp(compareUrl(CODE_ID, CODE_ID_2))
    const left = await screen.findByRole('combobox', { name: 'Left prompt' })
    await waitFor(() => expect(left).not.toBeDisabled())
    expect(left).toHaveValue(CODE_ID)
    const group = within(left).getByRole('group', { name: CODE_PATH })
    expect(
      within(group)
        .getAllByRole('option')
        .map((o) => [o.getAttribute('value'), o.textContent]),
    ).toEqual([
      [CODE_ID, 'Ppm.DraftService.BuildPrompt.systemPrompt · L42'],
      [CODE_ID_2, 'Ppm.DraftService.Summarise.userTemplate · L88'],
      [UNCERTAIN_ID, 'Ppm.DraftService.Labels.helpText · L120 · uncertain'],
    ])
    expect(
      within(left)
        .getAllByRole('group')
        .map((g) => g.getAttribute('label')),
    ).toEqual([CODE_PATH, PY_PATH])
  })

  it('sends both code-prompt ids to the diff, also after picking a side', async () => {
    const fetchMock = mockApi(api)
    const { router } = renderApp(compareUrl(CODE_ID, CODE_ID_2))
    await screen.findByLabelText('Diff summary')
    expect(
      requested(fetchMock, 'diff').map((p) => [p.get('left_path'), p.get('right_path')]),
    ).toEqual([[CODE_ID, CODE_ID_2]])

    const left = screen.getByRole('combobox', { name: 'Left prompt' })
    await waitFor(() => expect(left).not.toBeDisabled())
    fireEvent.change(left, { target: { value: PY_ID } })
    await waitFor(() => expect(search(router)).toMatchObject({ left_path: PY_ID, left_rev: C2 }))
    await waitFor(() =>
      expect(requested(fetchMock, 'diff').at(-1)?.get('left_path')).toBe(PY_ID),
    )
    expect(requested(fetchMock, 'diff').at(-1)?.get('right_path')).toBe(CODE_ID_2)
    expect(requested(fetchMock, 'versions').map((p) => p.get('path'))).toContain(PY_ID)
  })
})

describe('ids in the hash URL', () => {
  beforeEach(() => {
    window.location.hash = ''
  })

  const AWKWARD = [
    CODE_ID,
    PY_ID,
    'prompts/a b/ç 文.cs#Ns.C.M.x@3',
    'p/100% sure?.py#mod.A&B=1+2',
    '42',
  ]

  it.each(AWKWARD)('round-trips %s through the hash history', async (id) => {
    const fetchMock = mockApi(api)
    const first = renderApp('', createHashHistory())
    await first.router.navigate({
      to: '/repos/$repoId',
      params: { repoId: REPO_ID },
      search: { at: SHA_NOW, path: id },
    })
    const hash = window.location.hash
    // the id's own `#` is encoded: the only raw one starts the hash route
    expect(hash.indexOf('#', 1)).toBe(-1)
    expect(new URLSearchParams(hash.slice(hash.indexOf('?'))).get('path')).toBe(
      id === '42' ? '"42"' : id,
    )
    first.unmount()

    // a fresh page load from the same URL reads the same id and asks the API with it
    fetchMock.mockClear()
    const second = renderApp('', createHashHistory())
    await waitFor(() => expect(search(second.router).path).toBe(id))
    await waitFor(() =>
      expect(requested(fetchMock, 'versions').map((p) => p.get('path'))).toContain(id),
    )
    second.unmount()
  })

  it('writes the id of a clicked code prompt into the hash and reads it back', async () => {
    mockApi(api)
    const first = renderApp('', createHashHistory())
    await first.router.navigate({ to: '/repos/$repoId', params: { repoId: REPO_ID }, search: { at: SHA_NOW } })
    const nav = await promptsNav()
    fireEvent.click(within(nav).getByTitle('réviseur.SYSTEM_PROMPT'))
    await waitFor(() => expect(window.location.hash).toContain('path='))
    first.unmount()
    const second = renderApp('', createHashHistory())
    await waitFor(() => expect(search(second.router).path).toBe(PY_ID))
    await screen.findByRole('heading', { name: 'réviseur.SYSTEM_PROMPT' })
    second.unmount()
  })
})

describe('the model review of uncertain code prompts (design §18.3)', () => {
  /** The fixture API over a list with a model-confirmed prompt and one pending review. */
  const reviewedApi: ApiHandler = (url) =>
    url.pathname === `/api/repos/${REPO_ID}/prompts` ? { body: reviewedPrompts } : api(url)

  it('lists a model-confirmed prompt as "model", and one pending review as uncertain', async () => {
    mockApi(reviewedApi)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}`)
    const nav = await promptsNav()
    const group = within(nav).getByRole('list', { name: `Prompts in ${CODE_PATH}` })
    expect(within(group).getAllByRole('link').map((a) => a.textContent)).toEqual([
      'BuildPrompt.systemPromptL420.86static',
      'Review.reviewPromptL1500.50model',
    ])
    const model = within(group).getByTitle('confirmed by a model review')
    expect(model.textContent).toBe('model')
    expect(model.className).not.toContain('text-warn-text')
    // pending: still uncertain, so behind the toggle like any other uncertain prompt
    fireEvent.click(within(nav).getByRole('button', { name: 'Show uncertain (1)' }))
    const pending = await within(nav).findByTitle('Ppm.DraftService.Notes.notePrompt')
    expect(pending).toHaveAttribute('data-detected', 'uncertain')
    expect(pending.textContent).toBe('Notes.notePromptL1600.50uncertain')
  })

  it("shows the model's verdict as a reason chip next to the static ones", async () => {
    mockApi(reviewedApi)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(MODEL_ID)}`)
    const pane = await screen.findByRole('region', { name: 'Version' })
    await within(pane).findByRole('heading', { name: 'Ppm.DraftService.Review.reviewPrompt' })
    const place = within(pane).getByTestId('code-place')
    expect(within(place).getByText('model')).toHaveAttribute('title', 'confirmed by a model review')
    const reasons = within(pane).getByRole('list', { name: 'Reasons' })
    expect(within(reasons).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'name: reviewPrompt',
      'model: user — Asks a model to review a draft.',
    ])
  })

  it('shows "review pending" on a candidate the model has not answered yet', async () => {
    mockApi(reviewedApi)
    renderApp(`/repos/${REPO_ID}?at=${SHA_NOW}&path=${encodeURIComponent(PENDING_ID)}`)
    const pane = await screen.findByRole('region', { name: 'Version' })
    await within(pane).findByRole('heading', { name: 'Ppm.DraftService.Notes.notePrompt' })
    const label = within(within(pane).getByTestId('code-place')).getByText('uncertain')
    expect(label.className).toContain('text-warn-text')
    const reasons = within(pane).getByRole('list', { name: 'Reasons' })
    expect(within(reasons).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'name: notePrompt',
      'model: review pending',
    ])
  })
})
