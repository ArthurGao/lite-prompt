/**
 * The write token the backend put in the page (`<meta name="lite-prompt-token">`, design §13.2).
 * The API's POSTs need it in `X-Lite-Prompt-Token`; null when the page was not served by the
 * viewer (tests, `pnpm dev` without the meta).
 */
export function writeToken(): string | null {
  return document.querySelector<HTMLMetaElement>('meta[name="lite-prompt-token"]')?.content || null
}

export function writeHeaders(): Record<string, string> {
  const token = writeToken()
  return token ? { 'X-Lite-Prompt-Token': token } : {}
}
