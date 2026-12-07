import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { CREDENTIAL_KEY, encodeCredential } from '@/lib/credential'
import { LoginPage, afterLogin } from './LoginPage'

beforeEach(() => {
  sessionStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function fill(user: string, password: string) {
  fireEvent.change(screen.getByLabelText('User'), { target: { value: user } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

describe('LoginPage', () => {
  it('posts the credential, keeps it for the tab and returns to `next`', async () => {
    window.history.replaceState(null, '', `/login?next=${encodeURIComponent('/?q=1')}`)
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }))
    vi.stubGlobal('fetch', fetchMock)
    const navigate = vi.fn()
    render(<LoginPage navigate={navigate} />)
    fill('demo', 'pässwörd-1')
    await vi.waitFor(() => expect(navigate).toHaveBeenCalledExactlyOnceWith('/?q=1'))
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ user: 'demo', password: 'pässwörd-1' }),
    })
    expect(sessionStorage.getItem(CREDENTIAL_KEY)).toBe(encodeCredential('demo', 'pässwörd-1'))
  })

  it('says why a sign-in failed and keeps nothing', async () => {
    window.history.replaceState(null, '', '/login')
    vi.stubGlobal('fetch', vi.fn(async () => new Response('no', { status: 401 })))
    const navigate = vi.fn()
    render(<LoginPage navigate={navigate} />)
    fill('demo', 'wrong')
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong user or password.')
    expect(sessionStorage.getItem(CREDENTIAL_KEY)).toBeNull()
    expect(navigate).not.toHaveBeenCalled()
  })
})

describe('afterLogin', () => {
  it.each([
    ['?next=%2F', '', '/'],
    // the middleware's redirect keeps the hash route on the login URL
    ['?next=%2F', '#/repos/abc?at=f00', '/#/repos/abc?at=f00'],
    ['?next=%2F%23%2Frepos%2Fabc', '#/other', '/#/repos/abc'],
    ['?next=%2F%2Fevil.example', '', '/'],
    ['?next=https%3A%2F%2Fevil.example', '#/x', '/#/x'],
    ['', '', '/'],
  ])('%s with hash %s goes to %s', (search, hash, expected) => {
    expect(afterLogin(search, hash)).toBe(expected)
  })
})
