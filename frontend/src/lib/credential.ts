/**
 * The sign-in credential on the Vercel deployment (design §17.6): kept in `sessionStorage` for
 * the tab's lifetime and sent to the API as `Authorization: Basic`. Storage can be blocked
 * (private windows, site data off); then there is simply no credential.
 */

export const CREDENTIAL_KEY = 'lite-prompt.credential'

/** base64(user:password) over UTF-8, the `Basic` scheme's token. */
export function encodeCredential(user: string, password: string): string {
  let binary = ''
  for (const byte of new TextEncoder().encode(`${user}:${password}`)) binary += String.fromCharCode(byte)
  return btoa(binary)
}

export function readCredential(): string | null {
  try {
    return sessionStorage.getItem(CREDENTIAL_KEY)
  } catch {
    return null
  }
}

export function storeCredential(token: string): void {
  try {
    sessionStorage.setItem(CREDENTIAL_KEY, token)
  } catch {
    // blocked storage: the next API call answers 401 and leads back to the login page
  }
}

export function clearCredential(): void {
  try {
    sessionStorage.removeItem(CREDENTIAL_KEY)
  } catch {
    // nothing stored
  }
}
