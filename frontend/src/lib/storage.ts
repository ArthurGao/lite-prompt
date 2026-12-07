/**
 * Web Storage that never throws: private windows and site-data-off browsers block or refuse it,
 * and every caller then simply has nothing kept.
 */
export interface GuardedStorage {
  /** The stored value, or null when there is none or storage is blocked. */
  get(key: string): string | null
  /** False when storage refused (full, or blocked). */
  set(key: string, value: string): boolean
  remove(key: string): void
}

/** The guarded view of `localStorage`; looked up per call, so a blocked one is seen each time. */
export const guardedLocal: GuardedStorage = {
  get(key) {
    try {
      return localStorage.getItem(key)
    } catch {
      return null
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, value)
      return true
    } catch {
      return false
    }
  },
  remove(key) {
    try {
      localStorage.removeItem(key)
    } catch {
      // storage blocked: nothing was kept
    }
  },
}
