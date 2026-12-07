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

/*
 * Placeholders in a prompt found in code (design §18.1), by the backend's grammar
 * (`template.placeholders`, which names the variables): `{{ name }}`; `{name}`, `{a.b}`, `{0}`,
 * with a `:format` / `!r` / `,align` tail (and `{expr}` for non-literal parts); `${ name }`. An
 * expression such as `${a + b}` and JSON such as `{"k": 1}` are not placeholders.
 */
const NAME = String.raw`[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*`
const PLACEHOLDER = new RegExp(
  String.raw`\{\{\s*[A-Za-z_][\w.]*\s*\}\}|\$\{\s*${NAME}\s*\}|(?<![{$])\{(?:${NAME}|\d+)(?:[:!,][^{}\n]*)?\}(?!\})`,
  'g',
)

/** A line cut into plain text and placeholders, in order; joined they give the line back. */
export function placeholderParts(line: string): { text: string; placeholder: boolean }[] {
  const parts: { text: string; placeholder: boolean }[] = []
  let last = 0
  for (const match of line.matchAll(PLACEHOLDER)) {
    if (match.index > last) parts.push({ text: line.slice(last, match.index), placeholder: false })
    parts.push({ text: match[0], placeholder: true })
    last = match.index + match[0].length
  }
  if (last < line.length) parts.push({ text: line.slice(last), placeholder: false })
  return parts
}

function MarkedLine({ line }: { line: string }) {
  return placeholderParts(line).map((part, i) =>
    part.placeholder ? (
      <span key={i} data-placeholder="" className="rounded-[3px] bg-canvas text-ink-2 ring-1 ring-rule-strong ring-inset">
        {part.text}
      </span>
    ) : (
      part.text
    ),
  )
}

/**
 * One version's text: line numbers, mono, whitespace kept, rendered as text (never as HTML).
 * `markPlaceholders` (code prompts) gives each placeholder a subtle mark; the text stays the same.
 */
export function PromptText({
  content,
  label = content.id,
  markPlaceholders = false,
}: {
  content: Content
  label?: string
  markPlaceholders?: boolean
}) {
  if (content.text === '') {
    return <p className="rounded-md border border-rule bg-raised px-3 py-3 text-muted">Empty file.</p>
  }
  return (
    <ol
      aria-label={`Text of ${label}`}
      className="mono overflow-clip rounded-md border border-rule bg-raised py-1 leading-5"
    >
      {textLines(content.text).map((line, i) => (
        <li key={i} className="flex min-w-0 pr-2.5">
          <LineNo n={i + 1} />
          <span className="min-w-0 break-words whitespace-pre-wrap">
            {markPlaceholders ? <MarkedLine line={line} /> : line}
          </span>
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
