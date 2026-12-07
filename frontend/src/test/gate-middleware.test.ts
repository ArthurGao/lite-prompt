// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import middleware, { config, gate } from '../../middleware'
import { signSession } from '@/lib/gate'

const SECRET = 'test-secret-not-real'
const NOW = 1_800_000_000
const ENV = { SESSION_SECRET: SECRET }
const SITE = 'https://viewer.test'

function request(path: string, cookie?: string) {
  return new Request(SITE + path, { headers: cookie ? { cookie } : {} })
}

describe('middleware gate', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it.each(['/login', '/login?next=%2F', '/api/auth/login', '/api/auth/logout', '/assets/index-abc.js', '/favicon.ico'])(
    'lets %s through without a session',
    async (path) => {
      expect(await gate(request(path), ENV, NOW)).toBeNull()
    },
  )

  it.each([
    ['/', '/login?next=%2F'],
    ['/index.html', '/login?next=%2Findex.html'],
    ['/?q=1', '/login?next=%2F%3Fq%3D1'],
    ['/login/x', '/login?next=%2Flogin%2Fx'],
    ['/api/other', '/login?next=%2Fapi%2Fother'],
    ['/assets/..%2Findex.html', '/login?next=%2Fassets%2F..%252Findex.html'],
    // the URL parser already resolves an encoded dot segment
    ['/api/auth/%2e%2e/x', '/login?next=%2Fapi%2Fx'],
    ['/api/auth/..%2f..%2findex.html', '/login?next=%2Fapi%2Fauth%2F..%252f..%252findex.html'],
  ])('redirects %s without a session to the login page', async (path, location) => {
    const response = await gate(request(path), ENV, NOW)
    expect(response?.status).toBe(302)
    expect(response?.headers.get('location')).toBe(location)
  })

  it('lets a valid session through and turns away an expired or forged one', async () => {
    const value = await signSession(SECRET, NOW)
    expect(await gate(request('/', `a=1; lp_session=${value}`), ENV, NOW)).toBeNull()
    expect((await gate(request('/', `lp_session=${value}`), ENV, NOW + 43_200))?.status).toBe(302)
    const forged = await signSession('another-secret', NOW)
    expect((await gate(request('/', `lp_session=${forged}`), ENV, NOW))?.status).toBe(302)
  })

  it('closes the whole site without SESSION_SECRET', async () => {
    for (const env of [{}, { SESSION_SECRET: '' }]) {
      expect((await gate(request('/'), env, NOW))?.status).toBe(503)
      expect((await gate(request('/login'), env, NOW))?.status).toBe(503)
      expect((await gate(request('/assets/index-abc.js'), env, NOW))?.status).toBe(503)
    }
    // no matcher: the middleware sees every path, built assets included
    expect(config).toEqual({ runtime: 'nodejs' })
  })

  it('passes with Vercel`s next()', async () => {
    vi.stubEnv('SESSION_SECRET', SECRET)
    const passed = await middleware(request('/login'))
    expect(passed.headers.get('x-middleware-next')).toBe('1')
    expect((await middleware(request('/'))).status).toBe(302)
  })
})

describe('public access (owner decision 2026-12-07: an interview demo, no sign-in)', () => {
  it('opens every path when VITE_PUBLIC_ACCESS is "true", with no secret needed', async () => {
    for (const path of ['/', '/?x=1', '/login', '/assets/index-abc.js']) {
      expect(await gate(request(path), { VITE_PUBLIC_ACCESS: 'true' }, NOW)).toBeNull()
    }
  })

  it('stays closed for any other value: the opening is explicit', async () => {
    for (const value of ['1', 'yes', 'TRUE ', '']) {
      expect((await gate(request('/'), { VITE_PUBLIC_ACCESS: value }, NOW))?.status).toBe(503)
    }
  })
})
