/**
 * The sign-in gate of the Vercel deployment (design §17.6), shared by the routing middleware
 * (`middleware.ts`), the sign-in functions (`api/auth/*.ts`) and the login page. Web Crypto
 * only, so it runs on Vercel's Node and Edge runtimes alike; it reads no environment itself.
 */

export const SESSION_COOKIE = 'lp_session'
export const SESSION_TTL_SECONDS = 12 * 60 * 60

const encoder = new TextEncoder()

function base64url(bytes: Uint8Array): string {
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function fromBase64url(text: string): Uint8Array<ArrayBuffer> {
  const binary = atob(text.replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(binary, (char) => char.charCodeAt(0))
}

function hmacKey(secret: string | Uint8Array<ArrayBuffer>, usage: KeyUsage[]) {
  const raw = typeof secret === 'string' ? encoder.encode(secret) : secret
  return crypto.subtle.importKey('raw', raw, { name: 'HMAC', hash: 'SHA-256' }, false, usage)
}

/** A session cookie value: `<expiry, unix seconds>.<base64url HMAC-SHA256(secret, expiry)>`. */
export async function signSession(secret: string, nowSeconds: number): Promise<string> {
  const expiry = String(Math.floor(nowSeconds) + SESSION_TTL_SECONDS)
  const key = await hmacKey(secret, ['sign'])
  const mac = await crypto.subtle.sign('HMAC', key, encoder.encode(expiry))
  return `${expiry}.${base64url(new Uint8Array(mac))}`
}

// 32 bytes of HMAC-SHA256 are 43 base64url characters, unpadded.
const SESSION_VALUE = /^(\d{1,12})\.([A-Za-z0-9_-]{43})$/

/** True for a well-formed, unexpired value signed with `secret`; false for anything else. */
export async function verifySession(
  secret: string,
  value: string | null | undefined,
  nowSeconds: number,
): Promise<boolean> {
  const match = value ? SESSION_VALUE.exec(value) : null
  if (!match) return false
  const [, expiry = '', mac = ''] = match
  if (Number(expiry) <= nowSeconds) return false
  const key = await hmacKey(secret, ['verify'])
  // `verify` compares in constant time
  return crypto.subtle.verify('HMAC', key, fromBase64url(mac), encoder.encode(expiry))
}

/**
 * Timing-safe string equality: both sides go through HMAC under a fresh random key and the
 * fixed-size digests are compared without an early exit, so no prefix of the expected value
 * leaks through timing. Hashing time still follows each input's SHA-256 block count, which
 * says at most how many 64-byte blocks the expected value spans.
 */
export async function safeEqual(given: string, expected: string): Promise<boolean> {
  const key = await hmacKey(crypto.getRandomValues(new Uint8Array(32)), ['sign'])
  const digest = async (text: string) =>
    new Uint8Array(await crypto.subtle.sign('HMAC', key, encoder.encode(text)))
  const a = await digest(given)
  const b = await digest(expected)
  let diff = 0
  a.forEach((byte, i) => {
    diff |= byte ^ (b[i] ?? 0)
  })
  return diff === 0
}

/** `Set-Cookie` for the session: script-proof, HTTPS only, sent on top-level navigations. */
export function sessionCookie(value: string, maxAgeSeconds: number): string {
  return `${SESSION_COOKIE}=${value}; Path=/; Max-Age=${maxAgeSeconds}; HttpOnly; Secure; SameSite=Lax`
}

/** The value of cookie `name` in a `Cookie` header, or null. */
export function readCookie(header: string | null, name: string): string | null {
  for (const part of (header ?? '').split(';')) {
    const eq = part.indexOf('=')
    if (eq > 0 && part.slice(0, eq).trim() === name) return part.slice(eq + 1).trim()
  }
  return null
}

const ORIGIN = 'https://lite-prompt.invalid'

/**
 * Where to go after signing in: `next` when it is a path on this site, otherwise `/`. Only a
 * value that starts with a single `/` and still names this site once a browser has parsed it
 * (tabs and newlines dropped, `\` read as `/`, `/./` collapsed) is kept, in its parsed form.
 */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return '/'
  let url: URL
  try {
    url = new URL(next, ORIGIN)
  } catch {
    return '/'
  }
  if (url.origin !== ORIGIN || url.pathname.startsWith('//')) return '/'
  return url.pathname + url.search + url.hash
}
