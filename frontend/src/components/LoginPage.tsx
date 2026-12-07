import { type FormEvent, useState } from 'react'
import { encodeCredential, storeCredential } from '@/lib/credential'
import { safeNext } from '@/lib/gate'
import { Notice } from './ui'

const FAILURES: Record<number, string> = {
  401: 'Wrong user or password.',
  503: 'Sign-in is closed: the site is not configured.',
}

/**
 * Where to go once signed in. The middleware's redirect drops the hash route on the server, but
 * the browser carries the fragment over to `/login`, so it is put back on a `next` without one.
 */
export function afterLogin(search: string, hash: string): string {
  const target = safeNext(new URLSearchParams(search).get('next'))
  return target.includes('#') || !hash ? target : target + hash
}

/**
 * The sign-in page of the Vercel deployment (design §17.6), outside the router: `/login` is a
 * real path, the middleware's redirect target. A full page load follows a sign-in, so the
 * middleware sees the new cookie.
 */
export function LoginPage({ navigate = (url) => window.location.replace(url) }: { navigate?: (url: string) => void }) {
  const [user, setUser] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setFailure(null)
    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user, password }),
      })
      if (response.ok) {
        storeCredential(encodeCredential(user, password))
        navigate(afterLogin(window.location.search, window.location.hash))
        return
      }
      setFailure(FAILURES[response.status] ?? `Sign-in failed (HTTP ${response.status}).`)
    } catch {
      setFailure('Cannot reach the sign-in service.')
    }
    setBusy(false)
  }

  return (
    <main className="flex min-h-screen items-start justify-center bg-canvas px-4 pt-[18vh]">
      <form
        onSubmit={submit}
        aria-labelledby="login-title"
        className="flex w-full max-w-[320px] flex-col gap-3 rounded border border-rule bg-surface p-5"
      >
        <h1 id="login-title" className="font-semibold tracking-tight text-ink">
          lite-prompt
        </h1>
        <label className="flex flex-col gap-1 text-ink-2">
          User
          <input
            name="user"
            autoComplete="username"
            required
            value={user}
            onChange={(event) => setUser(event.target.value)}
            className="rounded border border-rule-strong bg-surface px-2 py-1 text-ink"
          />
        </label>
        <label className="flex flex-col gap-1 text-ink-2">
          Password
          <input
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            className="rounded border border-rule-strong bg-surface px-2 py-1 text-ink"
          />
        </label>
        {failure && <Notice tone="error">{failure}</Notice>}
        <button
          type="submit"
          disabled={busy}
          className="rounded bg-ink px-3 py-1.5 font-medium text-surface disabled:opacity-60"
        >
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </main>
  )
}
