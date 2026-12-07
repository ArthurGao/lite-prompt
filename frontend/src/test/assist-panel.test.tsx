import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AppInfo, AssistAnswer, AssistResult } from '@/client/types.gen'
import { CODE_KEY, FLASH_MS, findQuote, forgetCode, quoteNeedle, readCode, saveCode } from '@/lib/assist'
import {
  PATH,
  REPO_ID,
  SHA_NOW,
  V2,
  V3,
  content,
  diff,
  localInfo,
  prompts,
  repo,
  servedInfo,
  versions,
} from '@/test/fixtures'
import { AssistPanel } from '@/components/AssistPanel'
import { type Draft, type UseAsDraftResult, draftKey, loadDraft, saveDraft } from '@/lib/drafts'
import { type Reply, type RequestHandler, mockApi, renderApp, renderWithRouter } from '@/test/render'

/* The assistant panel (design §20.7) on the compare page and on a version's content view. Only
 * `fetch` is mocked; the answers are made up. */

const limits = { calls_per_code_per_day: 30, calls_per_day: 100 }
const servedAssist: AppInfo = { ...servedInfo, assist: { needs_code: true, limits } }
const localAssist: AppInfo = { ...localInfo, assist: { needs_code: false, limits } }

const GOOD_CODE = 'hm-demo-code-0123456789'
const ANSWER_ID = 'a'.repeat(64)

const RESULT: AssistResult = {
  verdict: 'mixed',
  summary: 'The change cites once but drops the terse tone.',
  issues: [
    { severity: 'high', quote: 'Cite every claim; once.', problem: 'Once is vague.', fix: 'Say once per source.' },
    { severity: 'low', quote: 'cite each source twice', problem: 'A paraphrase.', fix: 'Quote the text.' },
    { severity: 'medium', quote: null, problem: 'No length limit.', fix: 'Add one.' },
  ],
  suggestions: ['Name the reader.', 'Say how long an answer is.'],
  rewrite: 'You answer questions.\nCite every source once.\n',
}

function answer(extra: Partial<AssistAnswer> = {}): AssistAnswer {
  return {
    answer_id: ANSWER_ID,
    task: 'review_change',
    cached: false,
    truncated: [],
    model: { id: 'claude-sub', backend: 'gateway' },
    remaining_today: 28,
    result: RESULT,
    text: null,
    ...extra,
  }
}

const FOLLOW_UP: AssistAnswer = answer({ result: null, text: 'Because once per claim is vague.', remaining_today: 27 })

type Post = { path: string; body: Record<string, unknown> }

/**
 * The repo and compare APIs plus the assistant's: `info`, `check` (a code other than GOOD_CODE is
 * refused with 403), and `ask` (the button's answer, or the follow-up's). Every POST is recorded.
 */
function assistApi({
  info = localAssist,
  ask = () => ({ body: answer() }),
}: {
  info?: AppInfo
  ask?: (body: Record<string, unknown>) => Reply | Promise<Reply>
} = {}) {
  const posts: Post[] = []
  const handler: RequestHandler = async (url, request) => {
    const base = `/api/repos/${REPO_ID}`
    if (request.method === 'POST') {
      const body = (await request.clone().json()) as Record<string, unknown>
      posts.push({ path: url.pathname, body })
      if (url.pathname === '/api/assist/check') {
        if (!info.assist?.needs_code) return { body: { name: 'local', remaining_today: 99 } }
        return body.code === GOOD_CODE
          ? { body: { name: 'hm', remaining_today: 29 } }
          : {
              status: 403,
              body: { error: { code: 'assist_code_invalid', message: 'this assistant code is not valid' } },
            }
      }
      if (url.pathname === `${base}/assist`) {
        return body.follow_up ? { body: FOLLOW_UP } : ask(body)
      }
      if (url.pathname === `${base}/draft/diff`) return { body: diff }
      return undefined
    }
    switch (url.pathname) {
      case '/api/info':
        return { body: info }
      case base:
        return { body: repo }
      case `${base}/prompts`:
        return { body: prompts }
      case `${base}/versions`:
        return url.searchParams.get('path') === PATH ? { body: versions } : undefined
      case `${base}/diff`:
        return { body: diff }
      case `${base}/content`:
        return { body: content(url.searchParams.get('rev') ?? '') }
    }
    return undefined
  }
  return { handler, posts }
}

const p = encodeURIComponent(PATH)
const compareUrl = `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${p}&left_rev=${V2}&right_path=${p}&right_rev=${V3}`
const contentUrl = `/repos/${REPO_ID}?at=${SHA_NOW}&path=${p}&rev=${V3}`

/** Opens the collapsed panel; returns it. */
async function openPanel() {
  fireEvent.click(await screen.findByRole('button', { name: 'Assistant' }))
  return screen.getByRole('complementary', { name: 'Assistant' })
}

const scrolled = vi.fn()

beforeEach(() => {
  localStorage.removeItem(CODE_KEY)
  for (const key of Object.keys(localStorage)) if (key.startsWith('lite-prompt:draft:')) localStorage.removeItem(key)
  // jsdom lays nothing out and has no scrollIntoView: record which element was asked to scroll
  scrolled.mockReset()
  Element.prototype.scrollIntoView = function (this: Element) {
    scrolled(this)
  }
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('assistant code storage', () => {
  it('keeps the code trimmed, reads it back and forgets it', () => {
    expect(readCode()).toBeNull()
    expect(saveCode(`  ${GOOD_CODE}\n`)).toBe(true)
    expect(localStorage.getItem(CODE_KEY)).toBe(GOOD_CODE)
    expect(readCode()).toBe(GOOD_CODE)
    forgetCode()
    expect(localStorage.getItem(CODE_KEY)).toBeNull()
    expect(readCode()).toBeNull()
  })
})

describe('finding a quote', () => {
  it('finds the first line containing the quote’s first non-blank line', () => {
    const lines = ['You answer questions.', 'Cite every claim; once.', 'Cite every claim; once more.']
    expect(findQuote(lines, 'every claim')).toBe(1)
    expect(findQuote(lines, '\n  Cite every claim; once.  \nYou answer')).toBe(1)
    expect(findQuote(lines, 'cite each source twice')).toBe(-1)
    expect(findQuote(lines, ' \n ')).toBe(-1)
    expect(quoteNeedle('\n  a b \nc')).toBe('a b')
  })
})

describe('assistant panel', () => {
  it('is a collapsed tab until opened, and absent without an assistant', async () => {
    mockApi(assistApi().handler)
    const view = renderApp(compareUrl)
    const tab = await screen.findByRole('button', { name: 'Assistant' })
    expect(tab).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('button', { name: 'Review this change' })).toBeNull()
    fireEvent.click(tab)
    const panel = screen.getByRole('complementary', { name: 'Assistant' })
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Hide' })).toHaveAttribute('aria-expanded', 'true')
    view.unmount()

    const noAssist: AppInfo = { ...localInfo, assist: null }
    mockApi(assistApi({ info: noAssist }).handler)
    const { queryClient } = renderApp(compareUrl)
    await screen.findByLabelText('Diff summary')
    // the panel's decision rests on /api/info: wait until it has answered
    await waitFor(() => expect(queryClient.getQueryData(['info'])).toEqual(noAssist))
    expect(screen.queryByRole('button', { name: 'Assistant' })).toBeNull()
    expect(screen.queryByRole('complementary', { name: 'Assistant' })).toBeNull()
  })

  it('served: a wrong code shows the 403 message; a right one, pasted with spaces, is kept trimmed', async () => {
    const { handler, posts } = assistApi({ info: servedAssist })
    mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeDisabled()
    const field = within(panel).getByLabelText('Assistant code')

    fireEvent.change(field, { target: { value: 'wrong-code-0000000000000' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Use code' }))
    expect(await within(panel).findByRole('alert')).toHaveTextContent('this assistant code is not valid')
    expect(localStorage.getItem(CODE_KEY)).toBeNull()

    fireEvent.change(field, { target: { value: `  ${GOOD_CODE}\n` } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Use code' }))
    expect(await within(panel).findByText('hm · 29 left today')).toBeInTheDocument()
    expect(posts.map((post) => post.body)).toEqual([{ code: 'wrong-code-0000000000000' }, { code: GOOD_CODE }])
    expect(localStorage.getItem(CODE_KEY)).toBe(GOOD_CODE)
    expect(within(panel).queryByLabelText('Assistant code')).toBeNull()
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeEnabled()
  })

  it('served: a kept code is checked on opening; Forget code clears it and asks for one again', async () => {
    localStorage.setItem(CODE_KEY, GOOD_CODE)
    const { handler, posts } = assistApi({ info: servedAssist })
    mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    expect(await within(panel).findByText('hm · 29 left today')).toBeInTheDocument()
    expect(posts).toEqual([{ path: '/api/assist/check', body: { code: GOOD_CODE } }])

    fireEvent.click(within(panel).getByRole('button', { name: 'Forget code' }))
    expect(localStorage.getItem(CODE_KEY)).toBeNull()
    expect(within(panel).getByLabelText('Assistant code')).toHaveValue('')
    expect(within(panel).queryByText('hm · 29 left today')).toBeNull()
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeDisabled()
  })

  it('served: Forget code after typing a code leaves the field empty', async () => {
    mockApi(assistApi({ info: servedAssist }).handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    fireEvent.change(within(panel).getByLabelText('Assistant code'), { target: { value: GOOD_CODE } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Use code' }))
    await within(panel).findByText('hm · 29 left today')

    fireEvent.click(within(panel).getByRole('button', { name: 'Forget code' }))
    expect(localStorage.getItem(CODE_KEY)).toBeNull()
    expect(within(panel).getByLabelText('Assistant code')).toHaveValue('')
    expect(within(panel).getByRole('button', { name: 'Use code' })).toBeDisabled()
  })

  it('served: the code travels in the body of the ask, never in its URL', async () => {
    localStorage.setItem(CODE_KEY, GOOD_CODE)
    const { handler, posts } = assistApi({ info: servedAssist })
    const fetchMock = mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('hm · 29 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await within(panel).findByText(RESULT.summary)
    expect(posts[1]?.body.code).toBe(GOOD_CODE)
    const urls = fetchMock.mock.calls.map(([request]) => request.url)
    expect(urls.filter((u) => u.includes(GOOD_CODE))).toEqual([])
  })

  it('local: no code field; asks for the change of both sides and renders the whole answer as text', async () => {
    const { handler, posts } = assistApi()
    mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    expect(await within(panel).findByText('local · 99 left today')).toBeInTheDocument()
    expect(within(panel).queryByLabelText('Assistant code')).toBeNull()
    expect(within(panel).queryByRole('button', { name: 'Forget code' })).toBeNull()

    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect(await within(panel).findByText(RESULT.summary)).toBeInTheDocument()
    expect(posts.map((post) => post.body)).toEqual([
      {},
      {
        task: 'review_change',
        at: SHA_NOW,
        left: { path: PATH, rev: V2 },
        right: { path: PATH, rev: V3 },
      },
    ])
    expect(within(panel).getByTestId('verdict')).toHaveTextContent('mixed')
    const issues = within(panel).getAllByTestId('issue')
    expect(issues.map((issue) => within(issue).getByTestId('severity').textContent)).toEqual([
      'high',
      'low',
      'medium',
    ])
    expect(issues[0]).toHaveTextContent('Once is vague.')
    expect(issues[0]).toHaveTextContent('Say once per source.')
    const quote = within(issues[0]!).getByRole('button', { name: /Cite every claim; once\./ })
    expect(quote).toHaveClass('mono')
    expect(within(issues[2]!).queryByRole('button')).toBeNull() // no quote, nothing to find
    const suggestions = within(panel).getByRole('list', { name: 'Suggestions' })
    expect(within(suggestions).getAllByRole('listitem').map((li) => li.textContent)).toEqual(RESULT.suggestions)
    const rewrite = within(panel).getByLabelText('Suggested rewrite')
    expect(rewrite.tagName).toBe('PRE')
    expect(rewrite.textContent).toBe(RESULT.rewrite)
    expect(within(panel).getByText('local · 28 left today')).toBeInTheDocument()

    const writeText = vi.fn(async () => undefined)
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Copy' }))
    await within(panel).findByText('Copied')
    expect(writeText).toHaveBeenCalledWith(RESULT.rewrite)
  })

  it('says so when the browser refuses to copy the rewrite', async () => {
    mockApi(assistApi().handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await within(panel).findByText(RESULT.summary)
    const writeText = vi.fn(async () => {
      throw new DOMException('denied', 'NotAllowedError')
    })
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Copy' }))
    const said = await within(panel).findByText('Cannot copy here: select the text and copy it')
    expect(said).toHaveAttribute('role', 'status')
    expect(within(panel).queryByText('Copied')).toBeNull()
    expect(writeText).toHaveBeenCalledTimes(1)
  })

  it('two clicks in one task send one ask, and two submits one follow-up', async () => {
    const { handler, posts } = assistApi()
    mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    const button = within(panel).getByRole('button', { name: 'Review this change' })
    fireEvent.click(button)
    fireEvent.click(button)
    await within(panel).findByText(RESULT.summary)
    const asks = () => posts.filter((post) => post.path === `/api/repos/${REPO_ID}/assist`)
    expect(asks()).toHaveLength(1)

    fireEvent.change(within(panel).getByPlaceholderText('Ask a follow-up…'), { target: { value: 'why?' } })
    const ask = within(panel).getByRole('button', { name: 'Ask' })
    fireEvent.click(ask)
    fireEvent.click(ask)
    await within(panel).findByText(FOLLOW_UP.text!)
    expect(asks().map((post) => post.body.follow_up ?? null)).toEqual([
      null,
      { answer_id: ANSWER_ID, question: 'why?' },
    ])
  })

  it('renders markup in an answer as text, never as HTML', async () => {
    const markup = '<img src=x onerror=alert(1)>'
    mockApi(assistApi({ ask: () => ({ body: answer({ result: { ...RESULT, summary: markup, rewrite: markup } }) }) }).handler)
    const { container } = renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect(await within(panel).findAllByText(markup)).toHaveLength(2) // the summary and the rewrite
    expect(within(panel).getByLabelText('Suggested rewrite').textContent).toBe(markup)
    expect(container.querySelector('img')).toBeNull()
  })

  it('a quote click scrolls to the first diff line holding it; a quote not there says so', async () => {
    mockApi(assistApi().handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await within(panel).findByText(RESULT.summary)

    fireEvent.click(within(panel).getByRole('button', { name: /Cite every claim; once\./ }))
    expect(scrolled).toHaveBeenCalledTimes(1)
    expect(scrolled.mock.calls[0]![0]).toHaveAttribute('data-line', 'insert::2')
    expect(within(panel).queryByText('not found in the text')).toBeNull()

    fireEvent.click(within(panel).getByRole('button', { name: /cite each source twice/ }))
    expect(scrolled).toHaveBeenCalledTimes(1)
    const [, second] = within(panel).getAllByTestId('issue')
    expect(within(second!).getByText('not found in the text')).toBeInTheDocument()
  })

  it('a quote click marks the found diff line for FLASH_MS; a second click starts the time again', async () => {
    mockApi(assistApi().handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await within(panel).findByText(RESULT.summary)
    const quote = within(panel).getByRole('button', { name: /Cite every claim; once\./ })

    vi.useFakeTimers()
    try {
      fireEvent.click(quote)
      const line = scrolled.mock.calls[0]![0] as Element
      expect(line).toHaveAttribute('data-line', 'insert::2')
      // only the line found is marked
      expect([...document.querySelectorAll('[data-flash]')]).toEqual([line])
      vi.advanceTimersByTime(FLASH_MS / 2)
      fireEvent.click(quote) // starts the time over: the first one would have ended halfway below
      vi.advanceTimersByTime(FLASH_MS - 1)
      expect(line).toHaveAttribute('data-flash')
      vi.advanceTimersByTime(1)
      expect(line).not.toHaveAttribute('data-flash')
      expect(document.querySelectorAll('[data-flash]')).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('the footer says cached, what input was shortened, and the model', async () => {
    mockApi(assistApi({ ask: () => ({ body: answer({ cached: true, truncated: ['right'] }) }) }).handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    const footer = await within(panel).findByTestId('answer-footer')
    expect(footer.textContent).toBe('cached · input shortened: right · claude-sub')
  })

  it('the footer names only the model for a fresh, whole answer', async () => {
    mockApi(assistApi().handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect((await within(panel).findByTestId('answer-footer')).textContent).toBe('claude-sub')
  })

  it('takes one follow-up, then closes its input', async () => {
    const { handler, posts } = assistApi()
    mockApi(handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    await within(panel).findByText(RESULT.summary)

    const input = within(panel).getByPlaceholderText('Ask a follow-up…')
    expect(input).toHaveAttribute('maxlength', '1000')
    fireEvent.change(input, { target: { value: 'why?' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Ask' }))
    expect(await within(panel).findByText(FOLLOW_UP.text!)).toBeInTheDocument()
    expect(posts.at(-1)?.body).toEqual({
      task: 'review_change',
      at: SHA_NOW,
      follow_up: { answer_id: ANSWER_ID, question: 'why?' },
    })
    expect(within(panel).getByText('why?')).toBeInTheDocument()
    expect(within(panel).queryByPlaceholderText('Ask a follow-up…')).toBeNull()
    expect(within(panel).getByText('Press the button again to start over')).toBeInTheDocument()
    expect(within(panel).getByText('local · 27 left today')).toBeInTheDocument()

    // the button starts over: a new answer, the follow-up input back
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect(await within(panel).findByPlaceholderText('Ask a follow-up…')).toHaveValue('')
    expect(within(panel).queryByText(FOLLOW_UP.text!)).toBeNull()
  })

  it('shows a quota error in the panel while the diff stays', async () => {
    const message = 'the assistant’s daily limit (100 calls for everyone) is spent; it resets at 00:00 UTC'
    mockApi(
      assistApi({ ask: () => ({ status: 429, body: { error: { code: 'assist_quota', message } } }) }).handler,
    )
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect(await within(panel).findByRole('alert')).toHaveTextContent(message)
    expect(screen.getByLabelText('Diff summary')).toHaveTextContent('v2 2222222 → v3 3333333')
    expect(document.querySelectorAll('[data-line]').length).toBeGreaterThan(0)
  })

  it('says what it is doing while the model answers', async () => {
    let release: (reply: Reply) => void = () => undefined
    const held = new Promise<Reply>((resolve) => {
      release = resolve
    })
    mockApi(assistApi({ ask: () => held }).handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    const loading = await within(panel).findByText('Asking the model… up to a minute')
    expect(loading.closest('[role="status"]')).not.toBeNull()
    expect(within(panel).getByRole('button', { name: 'Review this change' })).toBeDisabled()
    release({ body: answer() })
    await within(panel).findByText(RESULT.summary)
    expect(within(panel).queryByText('Asking the model… up to a minute')).toBeNull()
  })

  it('content view: Suggest improvements asks about the shown version; a quote scrolls its text line', async () => {
    const { handler, posts } = assistApi({
      ask: () => ({
        body: answer({
          task: 'improve',
          result: { ...RESULT, verdict: null, issues: [{ ...RESULT.issues![0]!, quote: '{{ question }}' }] },
        }),
      }),
    })
    mockApi(handler)
    renderApp(contentUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    expect(within(panel).queryByRole('button', { name: 'Review this change' })).toBeNull()
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    expect(posts.at(-1)?.body).toEqual({ task: 'improve', at: SHA_NOW, target: { path: PATH, rev: V3 } })
    expect(within(panel).queryByTestId('verdict')).toBeNull()

    await screen.findByRole('list', { name: `Text of ${PATH}` })
    fireEvent.click(within(panel).getByRole('button', { name: /\{\{ question \}\}/ }))
    expect(scrolled).toHaveBeenCalledTimes(1)
    expect(scrolled.mock.calls[0]![0]).toHaveTextContent('{{ question }}')
    expect((scrolled.mock.calls[0]![0] as Element).tagName).toBe('LI')
  })

  it('content view: the text line a quote finds is marked for FLASH_MS', async () => {
    mockApi(
      assistApi({
        ask: () => ({
          body: answer({
            task: 'improve',
            result: { ...RESULT, verdict: null, issues: [{ ...RESULT.issues![0]!, quote: '{{ question }}' }] },
          }),
        }),
      }).handler,
    )
    renderApp(contentUrl)
    const panel = await openPanel()
    await within(panel).findByText('local · 99 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Suggest improvements' }))
    await within(panel).findByText(RESULT.summary)
    const text = await screen.findByRole('list', { name: `Text of ${PATH}` })

    vi.useFakeTimers()
    try {
      fireEvent.click(within(panel).getByRole('button', { name: /\{\{ question \}\}/ }))
      const marked = [...text.querySelectorAll('[data-flash]')]
      expect(marked).toHaveLength(1)
      expect(marked[0]!.tagName).toBe('LI')
      expect(marked[0]).toHaveTextContent('{{ question }}')
      vi.advanceTimersByTime(FLASH_MS)
      expect(document.querySelectorAll('[data-flash]')).toHaveLength(0)
    } finally {
      vi.useRealTimers()
    }
  })

  it('a code refused while asking is forgotten, and the field comes back', async () => {
    localStorage.setItem(CODE_KEY, GOOD_CODE)
    const refused = { error: { code: 'assist_code_invalid', message: 'this assistant code is not valid' } }
    mockApi(assistApi({ info: servedAssist, ask: () => ({ status: 403, body: refused }) }).handler)
    renderApp(compareUrl)
    const panel = await openPanel()
    await within(panel).findByText('hm · 29 left today')
    fireEvent.click(within(panel).getByRole('button', { name: 'Review this change' }))
    expect(await within(panel).findByRole('alert')).toHaveTextContent('this assistant code is not valid')
    expect(localStorage.getItem(CODE_KEY)).toBeNull()
    expect(within(panel).getByLabelText('Assistant code')).toBeInTheDocument()
  })
})

/* P9c (design §21.6): the panel beside a draft, and Use as draft on an answer's rewrite. */

const DRAFT_KEY = draftKey(repo, PATH)
const STAMP = '2026-12-07T10:00:00Z'
const ON_V2 = { path: PATH, rev: V2, number: 2 }
const ON_V3 = { path: PATH, rev: V3, number: 3 }

function stored(text: string, base = ON_V2): Draft {
  return { text, base, created: STAMP, updated: STAMP }
}

const draftCompareUrl = (left: string, right: string) =>
  `/repos/${REPO_ID}/compare?at=${SHA_NOW}&left_path=${p}&left_rev=${left}&right_path=${p}&right_rev=${right}`

/** Opens the panel, presses `button` and waits for the answer; returns the panel. */
async function answered(button: string) {
  const panel = await openPanel()
  await within(panel).findByText('local · 99 left today')
  fireEvent.click(within(panel).getByRole('button', { name: button }))
  await within(panel).findByText(RESULT.summary)
  return panel
}

describe('Use as draft', () => {
  it('content view: with no draft, creates one on the version shown and opens it in the editor', async () => {
    mockApi(assistApi({ ask: () => ({ body: answer({ task: 'improve' }) }) }).handler)
    const { router } = renderApp(contentUrl)
    const panel = await answered('Suggest improvements')
    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))

    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, path: PATH })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(loadDraft(DRAFT_KEY)).toMatchObject({ text: RESULT.rewrite, base: ON_V3 })
    await waitFor(() => expect(screen.getByRole('textbox', { name: 'Draft text' })).toHaveValue(RESULT.rewrite))
  })

  it('compare: targets the right side; a draft with edits is replaced only after the dialog', async () => {
    const edited = stored('Edited by hand.\n')
    saveDraft(DRAFT_KEY, edited)
    mockApi(assistApi().handler)
    const { router } = renderApp(compareUrl)
    const panel = await answered('Review this change')

    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    const dialog = await screen.findByRole('dialog', { name: 'Replace the draft?' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(loadDraft(DRAFT_KEY)).toEqual(edited)
    expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/compare`)

    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    const again = await screen.findByRole('dialog', { name: 'Replace the draft?' })
    fireEvent.click(within(again).getByRole('button', { name: 'Replace' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, path: PATH })
    expect(loadDraft(DRAFT_KEY)).toMatchObject({ text: RESULT.rewrite, base: ON_V3 }) // right: v3
  })

  it('compare: replaces a draft whose text is still its base’s at once', async () => {
    saveDraft(DRAFT_KEY, stored(content(V2).text)) // created from v2, never edited
    mockApi(assistApi().handler)
    const { router } = renderApp(compareUrl)
    const panel = await answered('Review this change')
    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(loadDraft(DRAFT_KEY)).toMatchObject({ text: RESULT.rewrite, base: ON_V3 })
  })

  it('draft on the right: reviews the draft’s text, follows up on what was asked, and fills that draft', async () => {
    saveDraft(DRAFT_KEY, stored('Draft text.\n'))
    const { handler, posts } = assistApi()
    mockApi(handler)
    const { router } = renderApp(draftCompareUrl(V2, 'DRAFT'))
    const panel = await answered('Review this change')
    const sides = { left: { path: PATH, rev: V2 }, right: { path: PATH, text: 'Draft text.\n' } }
    expect(posts.at(-1)?.body).toEqual({ task: 'review_change', at: SHA_NOW, ...sides })
    expect(within(panel).getByTestId('answer-footer').textContent).toBe('claude-sub')

    // the draft changes after the answer: the follow-up still sends the text the answer is about
    act(() => {
      saveDraft(DRAFT_KEY, stored('Draft text, edited later.\n'))
    })
    fireEvent.change(within(panel).getByPlaceholderText('Ask a follow-up…'), { target: { value: 'why?' } })
    fireEvent.click(within(panel).getByRole('button', { name: 'Ask' }))
    await within(panel).findByText(FOLLOW_UP.text!)
    expect(posts.at(-1)?.body).toEqual({
      task: 'review_change',
      at: SHA_NOW,
      ...sides,
      follow_up: { first_answer: RESULT, question: 'why?' },
    })

    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Replace' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(router.state.location.search).toEqual({ at: SHA_NOW, path: PATH })
    expect(loadDraft(DRAFT_KEY)).toMatchObject({ text: RESULT.rewrite, base: ON_V2, created: STAMP })
  })

  it('draft on the left: reviews it against the right version, whose draft takes the rewrite', async () => {
    saveDraft(DRAFT_KEY, stored('Draft text.\n'))
    const { handler, posts } = assistApi()
    mockApi(handler)
    const { router } = renderApp(draftCompareUrl('DRAFT', V3))
    const panel = await answered('Review this change')
    expect(posts.at(-1)?.body).toEqual({
      task: 'review_change',
      at: SHA_NOW,
      left: { path: PATH, text: 'Draft text.\n' },
      right: { path: PATH, rev: V3 },
    })
    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: 'Replace' }))
    await waitFor(() => expect(router.state.location.pathname).toBe(`/repos/${REPO_ID}/draft`))
    expect(loadDraft(DRAFT_KEY)).toMatchObject({ text: RESULT.rewrite, base: ON_V3 })
  })

  it('offers no Use as draft on an answer without a rewrite', async () => {
    mockApi(assistApi({ ask: () => ({ body: answer({ result: { ...RESULT, rewrite: null } }) }) }).handler)
    renderApp(compareUrl)
    const panel = await answered('Review this change')
    expect(within(panel).queryByRole('button', { name: 'Use as draft' })).toBeNull()
    expect(within(panel).queryByLabelText('Suggested rewrite')).toBeNull()
  })
})

/* Final review I2: what Use as draft says when the rewrite did not go in (design §21.6). */
describe('Use as draft notices', () => {
  it.each<[UseAsDraftResult, string | null]>([
    ['missing', 'This draft is no longer in this browser.'],
    ['unavailable', 'Not saved: this browser cannot keep drafts.'],
    ['saved', null],
    ['cancelled', null],
  ])('%s: %s', async (result, notice) => {
    mockApi(assistApi().handler)
    const onUseAsDraft = vi.fn(() => Promise.resolve(result))
    const review = { left: { path: PATH, rev: V2 }, right: { path: PATH, rev: V3 } }
    await renderWithRouter(
      <AssistPanel repoId={REPO_ID} at={SHA_NOW} review={review} onUseAsDraft={onUseAsDraft} />,
    )
    const panel = await answered('Review this change')
    fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
    await waitFor(() => expect(onUseAsDraft).toHaveBeenCalledTimes(1))
    expect(onUseAsDraft.mock.calls[0]).toEqual([RESULT.rewrite, expect.any(Function)])
    if (notice === null) {
      // the click settled: a second one may run (one Use as draft at a time while it is open)
      fireEvent.click(within(panel).getByRole('button', { name: 'Use as draft' }))
      await waitFor(() => expect(onUseAsDraft).toHaveBeenCalledTimes(2))
      expect(within(panel).queryByRole('alert')).toBeNull()
      expect(within(panel).queryByText(/browser/)).toBeNull()
    } else {
      expect((await within(panel).findByRole('alert')).textContent).toBe(notice)
    }
  })
})
