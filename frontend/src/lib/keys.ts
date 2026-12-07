import { useEffect, useRef } from 'react'

function typingInto(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return target.isContentEditable || ['INPUT', 'SELECT', 'TEXTAREA'].includes(target.tagName)
}

/**
 * J / K move to the next (older) / previous (newer) item, as in the Console mockup. Ignored while
 * the user types into a field or holds a modifier.
 */
export function useNextPreviousKeys(onNext: () => void, onPrevious: () => void) {
  const handlers = useRef({ onNext, onPrevious })
  useEffect(() => {
    handlers.current = { onNext, onPrevious }
  })
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.altKey || event.ctrlKey || event.metaKey || typingInto(event.target)) return
      if (event.key === 'j' || event.key === 'J') handlers.current.onNext()
      else if (event.key === 'k' || event.key === 'K') handlers.current.onPrevious()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}
