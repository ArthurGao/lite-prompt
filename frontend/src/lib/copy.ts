import { useState } from 'react'

/** What the page says after a Copy click; null before the first. */
export type CopyMessage = 'Copied' | 'Cannot copy here: select the text and copy it'

/**
 * Copy to the clipboard and say how it went. The clipboard can be missing (an insecure origin) or
 * refused (permissions): the message then asks the reader to copy by hand; nothing throws.
 */
export function useCopy(): { copied: CopyMessage | null; copy: (text: string) => Promise<void> } {
  const [copied, setCopied] = useState<CopyMessage | null>(null)
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied('Copied')
    } catch {
      setCopied('Cannot copy here: select the text and copy it')
    }
  }
  return { copied, copy }
}
