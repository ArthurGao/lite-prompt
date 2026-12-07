import type { Content } from '@/client/types.gen'
import { LineNo } from '@/components/DiffView'
import { Notice } from '@/components/ui'
import { errorCode, errorMessage } from '@/lib/errors'

/** The text split for display; a final newline ends the last line rather than opening another. */
export function textLines(text: string): string[] {
  const lines = text.split('\n')
  if (lines.length > 1 && lines[lines.length - 1] === '') lines.pop()
  return lines
}

/** One version's text: line numbers, mono, whitespace kept, rendered as text (never as HTML). */
export function PromptText({ content }: { content: Content }) {
  if (content.text === '') {
    return <p className="rounded-md border border-rule bg-raised px-3 py-3 text-muted">Empty file.</p>
  }
  return (
    <ol
      aria-label={`Text of ${content.path}`}
      className="mono overflow-clip rounded-md border border-rule bg-raised py-1 leading-5"
    >
      {textLines(content.text).map((line, i) => (
        <li key={i} className="flex min-w-0 pr-2.5">
          <LineNo n={i + 1} />
          <span className="min-w-0 break-words whitespace-pre-wrap">{line}</span>
        </li>
      ))}
    </ol>
  )
}

const UNREADABLE: Record<string, string> = {
  not_text: 'This version is not text, so there is nothing to show.',
  too_large: 'This version is larger than 1 MB, so it is not read.',
}

/**
 * A content request that failed. `not_text` / `too_large` (422) are facts about the file, shown as
 * a plain message; anything else is an error.
 */
export function ContentError({ error }: { error: unknown }) {
  const code = errorCode(error)
  const known = code ? UNREADABLE[code] : undefined
  if (known) {
    return (
      <p
        data-code={code}
        className="rounded-md border border-rule bg-raised px-3 py-3 text-ink-2"
        title={errorMessage(error)}
      >
        {known}
      </p>
    )
  }
  return (
    <Notice tone="error" className="py-3">
      Cannot load this version: {errorMessage(error)}
    </Notice>
  )
}
