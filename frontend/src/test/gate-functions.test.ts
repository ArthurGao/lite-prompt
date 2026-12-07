// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import { login } from '../../api/auth/login'
import { logout } from '../../api/auth/logout'
import * as gateModule from '@/lib/gate'
import { verifySession } from '@/lib/gate'

// Wraps the real comparison so a test can see that it, and nothing else, decides.
vi.mock('@/lib/gate', async (importOriginal) => {
  const real = await importOriginal<typeof import('@/lib/gate')>()
  return { ...real, safeEqual: vi.fn(real.safeEqual) }
})

const NOW = 1_800_000_000
const ENV = { DEMO_USER: 'demo', DEMO_PASSWORD: 'pässwörd-1', SESSION_SECRET: 'test-secret-not-real' }

function post(body: unknown, contentType = 'application/json') {
  return new Request('https://viewer.test/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': contentType },
    body: typeof body === 'string' ? body : JSON.stringify(body),
  })
}

function sessionFrom(response: Response): string | null {
  return /^lp_session=([^;]*)/.exec(response.headers.get('set-cookie') ?? '')?.[1] ?? null
}

afterEach(() => {
  vi.mocked(gateModule.safeEqual).mockClear()
})

describe('POST /api/auth/login', () => {
  it('sets a signed 12 h session cookie for the right user and password', async () => {
    const response = await login(post({ user: 'demo', password: 'pässwörd-1' }), ENV, NOW)
    expect(response.status).toBe(204)
    const cookie = response.headers.get('set-cookie') ?? ''
    expect(cookie).toMatch(/^lp_session=\d+\.[A-Za-z0-9_-]{43}; /)
    for (const attribute of ['Path=/', 'Max-Age=43200', 'HttpOnly', 'Secure', 'SameSite=Lax']) {
      expect(cookie.split('; ')).toContain(attribute)
    }
    expect(await verifySession(ENV.SESSION_SECRET, sessionFrom(response), NOW)).toBe(true)
    expect(response.headers.get('cache-control')).toBe('no-store')
  })

  it.each([
    ['wrong password', { user: 'demo', password: 'pässwörd-2' }],
    ['wrong user', { user: 'demo2', password: 'pässwörd-1' }],
    ['password prefix', { user: 'demo', password: 'pässwörd' }],
    ['empty', { user: '', password: '' }],
    ['non-strings', { user: ['demo'], password: { p: 1 } }],
    ['no body fields', {}],
  ])('answers 401 without a cookie (%s)', async (_, body) => {
    const response = await login(post(body), ENV, NOW)
    expect(response.status).toBe(401)
    expect(response.headers.get('set-cookie')).toBeNull()
  })

  it('compares both fields with safeEqual, even when the user is already wrong', async () => {
    const safeEqual = vi.mocked(gateModule.safeEqual)
    await login(post({ user: 'nobody', password: 'guess' }), ENV, NOW)
    expect(safeEqual.mock.calls).toEqual([
      ['nobody', 'demo'],
      ['guess', 'pässwörd-1'],
    ])
  })

  it.each(['DEMO_USER', 'DEMO_PASSWORD', 'SESSION_SECRET'] as const)(
    'closes sign-in (503) without %s',
    async (name) => {
      for (const value of [undefined, '']) {
        const response = await login(post({ user: 'demo', password: 'pässwörd-1' }), { ...ENV, [name]: value }, NOW)
        expect(response.status).toBe(503)
        expect(response.headers.get('set-cookie')).toBeNull()
      }
    },
  )

  it('takes only a JSON POST', async () => {
    const get = new Request('https://viewer.test/api/auth/login')
    expect((await login(get, ENV, NOW)).status).toBe(405)
    const form = post('user=demo&password=p%C3%A4ssw%C3%B6rd-1', 'application/x-www-form-urlencoded')
    expect((await login(form, ENV, NOW)).status).toBe(415)
    expect((await login(post('{not json'), ENV, NOW)).status).toBe(400)
  })
})

describe('POST /api/auth/logout', () => {
  it('expires the session cookie with the same attributes', () => {
    const response = logout(new Request('https://viewer.test/api/auth/logout', { method: 'POST' }))
    expect(response.status).toBe(204)
    expect(response.headers.get('set-cookie')).toBe(
      'lp_session=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax',
    )
    expect(logout(new Request('https://viewer.test/api/auth/logout')).status).toBe(405)
  })
})
