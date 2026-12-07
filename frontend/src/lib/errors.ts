/**
 * The message to show for a failed API call. With `throwOnError` the generated client throws the
 * parsed error body (`{error: {code, message}}`, design §12), not an Error; a network failure
 * throws a TypeError.
 */
export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message || 'unknown error'
  const message = envelope(error)?.message
  return typeof message === 'string' && message ? message : 'unknown error'
}

/** The API's error code (`not_text`, `too_large`, `git_error`, …), or null when there is none. */
export function errorCode(error: unknown): string | null {
  const code = envelope(error)?.code
  return typeof code === 'string' && code ? code : null
}

function envelope(error: unknown): { code?: unknown; message?: unknown } | null {
  if (typeof error !== 'object' || error === null || !('error' in error)) return null
  const inner = (error as { error: unknown }).error
  return typeof inner === 'object' && inner !== null ? inner : null
}

/** The entry for `code` in a per-code table; only the table's own keys count, so a code such as
 * `constructor` never reaches `Object.prototype`. */
export function byCode<T>(table: Readonly<Record<string, T>>, code: string | null): T | undefined {
  return code !== null && Object.hasOwn(table, code) ? table[code] : undefined
}
