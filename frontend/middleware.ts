/**
 * Vercel Routing Middleware (design §17.6): every page needs a valid session cookie from
 * `/login`; only the login page, the sign-in functions and static assets pass without one.
 * Without SESSION_SECRET the site is closed (503), never open — unless the deployment says,
 * exactly, `VITE_PUBLIC_ACCESS=true` (a public demo: the owner's decision of 2026-12-07).
 */
import { next } from '@vercel/functions/middleware'
import { SESSION_COOKIE, readCookie, verifySession } from './src/lib/gate.js'

// No matcher: every path, built assets included, so a missing secret closes all of it.
export const config = { runtime: 'nodejs' }

type Env = Record<string, string | undefined>

function isPublic(pathname: string): boolean {
  // An encoded `/`, `\` or `.` could step out of an allowed prefix after another decode.
  if (/%(2f|5c|2e)/i.test(pathname)) return false
  return (
    pathname === '/login' ||
    pathname === '/favicon.ico' ||
    pathname.startsWith('/api/auth/') ||
    pathname.startsWith('/assets/')
  )
}

/** The gate's decision: null lets the request through, a Response answers it. */
export async function gate(request: Request, env: Env, nowSeconds: number): Promise<Response | null> {
  if (env.VITE_PUBLIC_ACCESS === 'true') return null
  const secret = env.SESSION_SECRET
  if (!secret) {
    return new Response('Sign-in is not configured.', {
      status: 503,
      headers: { 'Cache-Control': 'no-store' },
    })
  }
  const url = new URL(request.url)
  if (isPublic(url.pathname)) return null
  const cookie = readCookie(request.headers.get('cookie'), SESSION_COOKIE)
  if (await verifySession(secret, cookie, nowSeconds)) return null
  const login = `/login?next=${encodeURIComponent(url.pathname + url.search)}`
  return new Response(null, {
    status: 302,
    headers: { Location: login, 'Cache-Control': 'no-store' },
  })
}

export default async function middleware(request: Request): Promise<Response> {
  return (await gate(request, process.env, Date.now() / 1000)) ?? next()
}
