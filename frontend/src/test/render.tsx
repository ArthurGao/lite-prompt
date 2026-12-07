import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import {
  type RouterHistory,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from '@tanstack/react-router'
import { render } from '@testing-library/react'
import type { ReactNode } from 'react'
import { vi } from 'vitest'
import { client } from '@/client/client.gen'
import { routeTree } from '@/routeTree.gen'

/** Origin for the test client: Node's `Request` needs an absolute URL. */
const ORIGIN = 'http://viewer.test'

/** A JSON reply, or raw text when `contentType` is set (e.g. a `text/x-diff` patch). */
export type Reply = { status?: number; body: unknown; contentType?: string }
export type ApiHandler = (url: URL) => Reply | undefined
/** An `ApiHandler` that may also read the request (method, body) or hold it open (a Promise). */
export type RequestHandler = (
  url: URL,
  request: Request,
) => Reply | undefined | Promise<Reply | undefined>

/**
 * Replaces `fetch` — the only boundary mocked — with a router over the API paths. Unknown
 * requests answer 404 in the API's error envelope, so a test never reaches the network.
 */
export function mockApi(handler: RequestHandler) {
  client.setConfig({ baseUrl: ORIGIN })
  const fetchMock = vi.fn(async (input: Request) => {
    const url = new URL(input.url)
    const reply = (await handler(url, input)) ?? {
      status: 404,
      body: { error: { code: 'not_found', message: `no fixture for ${url.pathname}` } },
    }
    const raw = reply.contentType !== undefined
    return new Response(raw ? String(reply.body) : JSON.stringify(reply.body), {
      status: reply.status ?? 200,
      headers: { 'Content-Type': reply.contentType ?? 'application/json' },
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function queryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } })
}

/**
 * The whole app at `url`, on memory history — or on `history` (e.g. the app's hash history over
 * jsdom's `window.location`). Returns the router to read its location and the query cache.
 */
export function renderApp(url: string, history?: RouterHistory) {
  const router = createRouter({
    routeTree,
    history: history ?? createMemoryHistory({ initialEntries: [url] }),
  })
  const cache = queryClient()
  const view = render(
    <QueryClientProvider client={cache}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return { router, queryClient: cache, ...view }
}

/** One component that renders `Link`s, inside a minimal router. */
export async function renderWithRouter(ui: ReactNode) {
  const rootRoute = createRootRoute({ component: () => ui })
  const router = createRouter({
    routeTree: rootRoute,
    history: createMemoryHistory({ initialEntries: ['/'] }),
  })
  await router.load()
  return render(
    <QueryClientProvider client={queryClient()}>
      {/* eslint-disable-next-line @typescript-eslint/no-explicit-any -- a test-only route tree */}
      <RouterProvider router={router as any} />
    </QueryClientProvider>,
  )
}
