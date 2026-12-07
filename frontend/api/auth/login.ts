/**
 * `POST /api/auth/login` (design §17.6): `{user, password}` as JSON against DEMO_USER /
 * DEMO_PASSWORD, compared in constant time; success sets the signed session cookie. Any missing
 * env var closes the site (503).
 */
import { SESSION_TTL_SECONDS, safeEqual, sessionCookie, signSession } from '../../src/lib/gate.js'

type Env = Record<string, string | undefined>

const noStore = { 'Cache-Control': 'no-store' }

export async function login(request: Request, env: Env, nowSeconds: number): Promise<Response> {
  const { DEMO_USER: user, DEMO_PASSWORD: password, SESSION_SECRET: secret } = env
  if (!user || !password || !secret) {
    return new Response('Sign-in is not configured.', { status: 503, headers: noStore })
  }
  if (request.method !== 'POST') {
    return new Response(null, { status: 405, headers: { ...noStore, Allow: 'POST' } })
  }
  // JSON only: a cross-site HTML form cannot send it without a preflight (login CSRF).
  if (!(request.headers.get('content-type') ?? '').toLowerCase().startsWith('application/json')) {
    return new Response('Send JSON.', { status: 415, headers: noStore })
  }
  let body: unknown
  try {
    body = await request.json()
  } catch {
    return new Response('Malformed JSON.', { status: 400, headers: noStore })
  }
  const given = (typeof body === 'object' && body !== null ? body : {}) as Record<string, unknown>
  const givenUser = typeof given.user === 'string' ? given.user : ''
  const givenPassword = typeof given.password === 'string' ? given.password : ''
  // Both comparisons always run: a wrong user takes as long as a wrong password.
  const userOk = await safeEqual(givenUser, user)
  const passwordOk = await safeEqual(givenPassword, password)
  if (!(userOk && passwordOk)) {
    return new Response('Wrong user or password.', { status: 401, headers: noStore })
  }
  return new Response(null, {
    status: 204,
    headers: {
      ...noStore,
      'Set-Cookie': sessionCookie(await signSession(secret, nowSeconds), SESSION_TTL_SECONDS),
    },
  })
}

export default {
  fetch(request: Request): Promise<Response> {
    return login(request, process.env, Date.now() / 1000)
  },
}
