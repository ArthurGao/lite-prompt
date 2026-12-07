import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'
import { HINT_KEY } from '@/lib/hint'

// The first-visit hint stays out of every test unless a test removes this flag (node-environment
// tests, such as the gate's, have no storage).
beforeEach(() => globalThis.localStorage?.setItem(HINT_KEY, '1'))
afterEach(cleanup)

// jsdom has `<dialog open>` but not its methods: open and close it the way a browser does (the
// modal's focus trap and Escape → `cancel` are the browser's; tests fire `cancel` themselves).
if (typeof HTMLDialogElement !== 'undefined' && !('showModal' in HTMLDialogElement.prototype)) {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
    close(this: HTMLDialogElement) {
      if (!this.hasAttribute('open')) return
      this.removeAttribute('open')
      this.dispatchEvent(new Event('close'))
    },
  })
}
