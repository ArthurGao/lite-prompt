import { askAssistant, checkAssistCode } from '@/client/sdk.gen'
import type { AssistAnswer, AssistCheck, AssistRequest } from '@/client/types.gen'
import { prefersReducedMotion } from './spotlight'
import { guardedLocal } from './storage'
import { writeHeaders } from './token'

/**
 * The prompt assistant's page side (design §20.7): the access code kept in this browser, the two
 * calls, and finding an answer's quote in the text on screen.
 */

/**
 * Where this browser keeps the assistant code (§20.9: `localStorage`, a demo convenience, so a
 * link opened in a new tab keeps working). The code goes only into this key and the JSON bodies
 * of `/assist/check` and `/assist`: never a URL, a query key or the console.
 */
export const CODE_KEY = 'lite-prompt:assist-code'

/** The kept code, trimmed; null when there is none or storage is blocked. */
export function readCode(): string | null {
  return guardedLocal.get(CODE_KEY)?.trim() || null
}

/** Keeps `code`, trimmed (a pasted code often carries spaces or a newline); false when storage
 * refused, so the code then lasts for this page only. */
export function saveCode(code: string): boolean {
  return guardedLocal.set(CODE_KEY, code.trim())
}

/** Forget code: removes the kept code. */
export function forgetCode(): void {
  guardedLocal.remove(CODE_KEY)
}

/** `POST /api/assist/check`: whose `code` is and its calls left today; local mode sends none. */
export async function checkCode(code: string | null): Promise<AssistCheck> {
  return (
    await checkAssistCode({
      body: code === null ? {} : { code },
      headers: writeHeaders(),
      throwOnError: true,
    })
  ).data
}

/** `POST /api/repos/{repo_id}/assist`: a button's answer or a follow-up's. */
export async function ask(repoId: string, body: AssistRequest): Promise<AssistAnswer> {
  return (
    await askAssistant({
      path: { repo_id: repoId },
      body,
      headers: writeHeaders(),
      throwOnError: true,
    })
  ).data
}

/** What is searched for: the quote's first non-blank line, trimmed (a model's excerpt may span
 * lines, or carry the text's indentation loosely); null when the quote is blank. */
export function quoteNeedle(quote: string): string | null {
  for (const line of quote.split('\n')) {
    const trimmed = line.trim()
    if (trimmed) return trimmed
  }
  return null
}

/** The index of the first of `lines` that contains the quote, or -1 (the model paraphrased). */
export function findQuote(lines: readonly string[], quote: string): number {
  const needle = quoteNeedle(quote)
  return needle === null ? -1 : lines.findIndex((line) => line.includes(needle))
}

/** How long a revealed line stays marked (`data-flash`, styles.css: its fade lasts as long). */
export const FLASH_MS = 1500

const flashTimers = new WeakMap<Element, ReturnType<typeof setTimeout>>()

/**
 * Marks `line` with `data-flash` for `FLASH_MS`, so a line already on screen still shows which one
 * was meant. A second reveal of the same line starts the time and the animation over. An attribute,
 * not a class: React owns `className` and would drop or keep a class it did not set.
 */
function flashLine(line: Element) {
  const running = flashTimers.get(line)
  if (running !== undefined) {
    clearTimeout(running)
    line.removeAttribute('data-flash')
    line.getBoundingClientRect() // a style flush, so the animation restarts
  }
  line.setAttribute('data-flash', '')
  flashTimers.set(
    line,
    setTimeout(() => {
      line.removeAttribute('data-flash')
      flashTimers.delete(line)
    }, FLASH_MS),
  )
}

/** Scrolls a found line into view and marks it briefly; false when there is none (the panel then
 * says so). */
export function revealLine(line: Element | null | undefined): boolean {
  if (!line) return false
  line.scrollIntoView?.({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  flashLine(line)
  return true
}

/**
 * Scrolls to the line holding `quote` among `texts`: `elementAt(index)` is the on-screen node of
 * the `index`-th text. False when no text holds the quote or its node is not on screen.
 */
export function revealQuote(
  texts: readonly string[],
  quote: string,
  elementAt: (index: number) => Element | null | undefined,
): boolean {
  const index = findQuote(texts, quote)
  return index >= 0 && revealLine(elementAt(index))
}
