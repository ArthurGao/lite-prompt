import type { Client } from '@/client/client'
import { clearCredential, readCredential } from './credential'

/**
 * The API's origin on the Vercel deployment (design §17.6), from the build-time `VITE_API_BASE`;
 * null when unset: `pnpm dev` and the viewer served by the backend call their own origin.
 */
export function apiBase(): string | null {
  const base = import.meta.env.VITE_API_BASE?.trim()
  return base ? base.replace(/\/+$/, '') : null
}

/**
 * A public deployment (build-time `VITE_PUBLIC_ACCESS=true`, exactly): no sign-in, no credential;
 * the API behind it is public too (design §17.6, the owner's interview demo).
 */
export function publicAccess(): boolean {
  return import.meta.env.VITE_PUBLIC_ACCESS === 'true'
}

/** The login page that returns to `path` after signing in. */
export function loginUrl(path: string): string {
  return `/login?next=${encodeURIComponent(path)}`
}

function here(): string {
  return window.location.pathname + window.location.search + window.location.hash
}

/**
 * Points the generated client at `base` with the stored credential as `Authorization: Basic`;
 * a 401 forgets the credential and goes to the login page. With no `base` the client stays as
 * it is: same origin, no credential (the write token is added per call, `token.ts`).
 */
export function configureApi(
  client: Client,
  base: string | null,
  navigate: (url: string) => void = (url) => window.location.assign(url),
  options: { publicAccess?: boolean } = {},
): void {
  if (!base) return
  client.setConfig({ baseUrl: base })
  if (options.publicAccess) return // nothing to send, nowhere to sign in
  client.interceptors.request.use((request) => {
    const credential = readCredential()
    if (credential) request.headers.set('Authorization', `Basic ${credential}`)
    return request
  })
  client.interceptors.response.use((response) => {
    if (response.status === 401) {
      clearCredential()
      navigate(loginUrl(here()))
    }
    return response
  })
}

/** Sign-out on the Vercel deployment: forget the credential, expire the session cookie. */
export async function signOut(navigate: (url: string) => void = (url) => window.location.replace(url)) {
  clearCredential()
  try {
    await fetch('/api/auth/logout', { method: 'POST' })
  } catch {
    // offline: the cookie lapses on its own; the credential is already gone
  }
  navigate('/login')
}
