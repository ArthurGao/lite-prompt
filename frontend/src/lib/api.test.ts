import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createClient, createConfig } from '@/client/client'
import { listRepos } from '@/client/sdk.gen'
import { apiBase, configureApi, publicAccess, signOut } from './api'
import { CREDENTIAL_KEY, encodeCredential } from './credential'

const API = 'https://lite-prompt.api.test'

function stubFetch(status = 200) {
  const body = status === 200 ? [] : { error: { code: 'denied', message: 'denied' } }
  const fetchMock = vi.fn<(input: Request) => Promise<Response>>(
    async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function sent(fetchMock: ReturnType<typeof stubFetch>): Request {
  const input = fetchMock.mock.calls[0]?.[0]
  if (!(input instanceof Request)) throw new Error('the client did not send a Request')
  return input
}

beforeEach(() => {
  sessionStorage.clear()
  window.history.replaceState(null, '', '/#/repos/abc?at=f00')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('API origin and credential (design §17.6)', () => {
  it('reads VITE_API_BASE without a trailing slash, null when unset', () => {
    vi.stubEnv('VITE_API_BASE', `${API}/`)
    expect(apiBase()).toBe(API)
    vi.stubEnv('VITE_API_BASE', '')
    expect(apiBase()).toBeNull()
  })

  it('with a base, sends every call there with the stored credential as Basic auth', async () => {
    const client = createClient(createConfig())
    configureApi(client, API, vi.fn())
    sessionStorage.setItem(CREDENTIAL_KEY, encodeCredential('demo', 'pässwörd-1'))
    const fetchMock = stubFetch()
    await listRepos({ client, throwOnError: true })
    const request = sent(fetchMock)
    expect(request.url).toBe(`${API}/api/repos`)
    expect(request.headers.get('authorization')).toBe(`Basic ${btoa('demo:pÃ¤sswÃ¶rd-1')}`)
  })

  it('without a base, stays on the page origin and sends no credential', async () => {
    const client = createClient(createConfig())
    configureApi(client, null, vi.fn())
    expect(client.getConfig().baseUrl).toBeUndefined()
    expect(client.interceptors.request.fns).toHaveLength(0)
    sessionStorage.setItem(CREDENTIAL_KEY, encodeCredential('demo', 'x'))
    // Node's Request needs an absolute URL: give the client the page's own origin
    client.setConfig({ baseUrl: window.location.origin })
    const fetchMock = stubFetch()
    await listRepos({ client, throwOnError: true })
    const request = sent(fetchMock)
    expect(new URL(request.url).origin).toBe(window.location.origin)
    expect(request.headers.get('authorization')).toBeNull()
  })

  it('on a 401 forgets the credential and goes to the login page with the current view', async () => {
    const client = createClient(createConfig())
    const navigate = vi.fn()
    configureApi(client, API, navigate)
    sessionStorage.setItem(CREDENTIAL_KEY, encodeCredential('demo', 'old'))
    stubFetch(401)
    await listRepos({ client })
    expect(sessionStorage.getItem(CREDENTIAL_KEY)).toBeNull()
    expect(navigate).toHaveBeenCalledExactlyOnceWith(`/login?next=${encodeURIComponent('/#/repos/abc?at=f00')}`)
  })

  it('leaves the credential alone on other errors', async () => {
    const client = createClient(createConfig())
    const navigate = vi.fn()
    configureApi(client, API, navigate)
    sessionStorage.setItem(CREDENTIAL_KEY, 'kept')
    stubFetch(403)
    await listRepos({ client })
    expect(sessionStorage.getItem(CREDENTIAL_KEY)).toBe('kept')
    expect(navigate).not.toHaveBeenCalled()
  })

  it('signs out: forgets the credential, expires the cookie, goes to /login', async () => {
    sessionStorage.setItem(CREDENTIAL_KEY, 'kept')
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetchMock)
    const navigate = vi.fn()
    await signOut(navigate)
    expect(sessionStorage.getItem(CREDENTIAL_KEY)).toBeNull()
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/logout', { method: 'POST' })
    expect(navigate).toHaveBeenCalledExactlyOnceWith('/login')
  })
})

describe('public access (no sign-in)', () => {
  it('reads VITE_PUBLIC_ACCESS exactly', () => {
    vi.stubEnv('VITE_PUBLIC_ACCESS', 'true')
    expect(publicAccess()).toBe(true)
    vi.stubEnv('VITE_PUBLIC_ACCESS', 'yes')
    expect(publicAccess()).toBe(false)
  })

  it('calls the API origin with no credential and never sends anyone to /login', async () => {
    const client = createClient(createConfig())
    const navigate = vi.fn()
    configureApi(client, API, navigate, { publicAccess: true })
    sessionStorage.setItem(CREDENTIAL_KEY, encodeCredential('demo', 'x'))
    const fetchMock = stubFetch(401)
    await listRepos({ client })
    const request = sent(fetchMock)
    expect(request.url).toBe(`${API}/api/repos`)
    expect(request.headers.get('authorization')).toBeNull()
    expect(navigate).not.toHaveBeenCalled()
  })
})
