import type { CodeContext, PromptSummary } from '@/client/types.gen'
import { LineNo } from '@/components/DiffView'
import { LANGUAGE_LABEL, confidenceLabel } from '@/lib/prompts'

/* The pieces that show a prompt found in code (design §18.5): language, score, how it was found. */

export function LanguageBadge({ language }: { language: PromptSummary['language'] }) {
  if (!language) return null
  return (
    <span
      title={language}
      className="rounded-[3px] bg-canvas px-1 text-[10px] font-semibold text-ink-2"
    >
      {LANGUAGE_LABEL[language]}
    </span>
  )
}

export function ConfidenceChip({ confidence }: { confidence: PromptSummary['confidence'] }) {
  const label = confidenceLabel(confidence)
  if (label === undefined) return null
  return (
    <span
      title={`static score ${label}`}
      className="mono rounded-[3px] border border-rule-strong px-1 text-[10px] leading-4 text-ink-2"
    >
      {label}
    </span>
  )
}

const DETECTED_TITLE: Record<NonNullable<PromptSummary['detected_by']>, string> = {
  static: 'found by the static score',
  model: 'confirmed by a model review',
  config: 'listed in the repo config',
  uncertain: 'uncertain: not confirmed as a prompt',
}

/** How the prompt was recognised; "uncertain" in amber. */
export function DetectedLabel({ detectedBy }: { detectedBy: PromptSummary['detected_by'] }) {
  if (!detectedBy) return null
  return (
    <span
      title={DETECTED_TITLE[detectedBy]}
      className={`text-[11px] ${detectedBy === 'uncertain' ? 'text-warn-text' : 'text-muted'}`}
    >
      {detectedBy}
    </span>
  )
}

/** The signals behind the score, one chip each. */
export function ReasonChips({ reasons }: { reasons: string[] }) {
  if (reasons.length === 0) return null
  return (
    <ul aria-label="Reasons" className="flex flex-wrap gap-1">
      {reasons.map((reason, i) => (
        <li
          key={i}
          className="mono rounded-[3px] border border-rule bg-raised px-1.5 text-[11px] text-ink-2"
        >
          {reason}
        </li>
      ))}
    </ul>
  )
}

/**
 * The code around the string, folded: real file line numbers, the string's own lines
 * (`string_first`..`string_last`) highlighted. Rendered as text.
 */
export function CodeAround({ context }: { context: CodeContext }) {
  return (
    <details className="rounded-md border border-rule bg-raised">
      <summary className="cursor-pointer px-3 py-1.5 text-ink-2 select-none">Code around it</summary>
      <ol aria-label="Code around the string" className="mono overflow-x-auto border-t border-rule py-1 leading-5">
        {context.lines.map((line, i) => {
          const n = context.first_line + i
          const inString = n >= context.string_first && n <= context.string_last
          return (
            <li key={n} data-line={n} className={`flex min-w-0 pr-2.5 ${inString ? 'bg-select' : ''}`}>
              <LineNo n={n} />
              {inString ? (
                <mark className="bg-transparent whitespace-pre text-ink">{line}</mark>
              ) : (
                <span className="whitespace-pre text-ink-2">{line}</span>
              )}
            </li>
          )
        })}
      </ol>
    </details>
  )
}
