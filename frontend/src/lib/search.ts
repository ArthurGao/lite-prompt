/**
 * Search-param readers for the routes. TanStack's default parser JSON-parses values, so a value
 * that looks like a number arrives as one; a path or sha is always read back as a string.
 */
export function optionalString(value: unknown): string | undefined {
  if (typeof value === 'string') return value || undefined
  if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  return undefined
}

export type DiffLayout = 'split' | 'unified'

export function diffLayout(value: unknown): DiffLayout {
  return value === 'unified' ? 'unified' : 'split'
}

/** `full=1` asks for the whole file (`context=-1`); anything else is the default context. */
export function fullFlag(value: unknown): 0 | 1 {
  return value === 1 || value === '1' || value === true ? 1 : 0
}
