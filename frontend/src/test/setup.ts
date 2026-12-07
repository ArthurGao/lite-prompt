import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach } from 'vitest'
import { HINT_KEY } from '@/lib/hint'

// The first-visit hint stays out of every test unless a test removes this flag (node-environment
// tests, such as the gate's, have no storage).
beforeEach(() => globalThis.localStorage?.setItem(HINT_KEY, '1'))
afterEach(cleanup)
