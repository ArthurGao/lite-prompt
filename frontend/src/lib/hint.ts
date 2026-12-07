import { useState } from 'react'

/** Set once the visitor dismisses the repo page's first-visit hint; its value is never read. */
export const HINT_KEY = 'lite-prompt:hint-dismissed'

function dismissedBefore(): boolean {
  try {
    return localStorage.getItem(HINT_KEY) !== null
  } catch {
    return false // storage blocked: show the hint; dismissing it then lasts for this page only
  }
}

/** Whether the first-visit hint shows, and how to dismiss it for good (this browser). */
export function useFirstVisitHint(): [boolean, () => void] {
  const [shown, setShown] = useState(() => !dismissedBefore())
  const dismiss = () => {
    setShown(false)
    try {
      localStorage.setItem(HINT_KEY, '1')
    } catch {
      // storage blocked or full: hidden until the page reloads
    }
  }
  return [shown, dismiss]
}
