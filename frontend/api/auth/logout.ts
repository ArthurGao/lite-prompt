/** `POST /api/auth/logout` (design §17.6): expires the session cookie. */
import { sessionCookie } from '../../src/lib/gate.js'

export function logout(request: Request): Response {
  if (request.method !== 'POST') {
    return new Response(null, { status: 405, headers: { Allow: 'POST', 'Cache-Control': 'no-store' } })
  }
  return new Response(null, {
    status: 204,
    headers: { 'Cache-Control': 'no-store', 'Set-Cookie': sessionCookie('', 0) },
  })
}

export default {
  fetch(request: Request): Response {
    return logout(request)
  },
}
