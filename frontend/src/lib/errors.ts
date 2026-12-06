/**
 * The message to show for a failed API call. With `throwOnError` the generated client throws the
 * parsed error body (`{error: {code, message}}`, design §12), not an Error; a network failure
 * throws a TypeError.
 */
export function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message || 'unknown error'
  if (typeof error === 'object' && error !== null && 'error' in error) {
    const inner = (error as { error: unknown }).error
    if (typeof inner === 'object' && inner !== null && 'message' in inner) {
      const message = (inner as { message: unknown }).message
      if (typeof message === 'string' && message) return message
    }
  }
  return 'unknown error'
}
