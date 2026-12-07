import type { ReactNode } from 'react'
import type { Mark } from '@/client/types.gen'
import { errorMessage } from '@/lib/errors'

/** The colour sets shared by banners and chips: good (insertion green), warn, error, info. */
export const TONES = {
  good: 'border-ins-mark/40 bg-ins-line text-ins-text',
  warn: 'border-warn-mark/40 bg-warn-wash text-warn-text',
  info: 'border-rule bg-raised text-ink-2',
  error: 'border-del-mark/40 bg-del-line text-del-text',
} as const

const NOTICE_TONES = { warn: TONES.warn, info: TONES.info, error: TONES.error } as const

/** The app's button look, for buttons and for links that act as one. */
export const BUTTON =
  'rounded border border-rule-strong bg-raised px-2 py-0.5 text-ink hover:bg-hover disabled:opacity-60'

/** A button that removes something (Discard and its confirmation), in the deletion orange. */
export const DESTRUCTIVE_BUTTON =
  'rounded border border-del-mark/60 bg-del-line px-2 py-0.5 font-medium text-del-text hover:bg-del-word disabled:opacity-60'

/** A one-line banner; `warn` is the amber of the working copy, `error` the deletion orange. */
export function Notice({
  tone,
  children,
  className = '',
}: {
  tone: keyof typeof NOTICE_TONES
  children: ReactNode
  className?: string
}) {
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`flex flex-wrap items-center gap-2 rounded border px-3 py-1.5 ${NOTICE_TONES[tone]} ${className}`}
    >
      {children}
    </div>
  )
}

/** Loading text for a pane: never a spinner without words. */
export function Loading({ what }: { what: string }) {
  return <p className="px-3.5 py-3 text-muted">Loading {what}…</p>
}

/** A failed request, with the API's message. */
export function LoadError({ what, error }: { what: string; error: unknown }) {
  return (
    <p role="alert" className="px-3.5 py-3 text-del-text">
      Cannot load {what}: {errorMessage(error)}
    </p>
  )
}

/** The small uppercase title of a pane. */
export function PaneTitle({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2 px-3.5 pb-2 text-[11px] font-semibold tracking-wider text-muted uppercase">
      {children}
    </div>
  )
}

/**
 * A release-tag chip. A tag cut on a branch that changed the prompt (`differs`) is drawn dashed
 * in amber and says so, so it never reads as "this version is that release".
 */
export function MarkChip({ mark, versionLabel }: { mark: Mark; versionLabel?: string }) {
  if (mark.differs) {
    const title = `tag ${mark.tag} differs from ${versionLabel ?? 'this version'}`
    return (
      <span
        data-differs="true"
        title={title}
        aria-label={title}
        className="rounded-[3px] border border-dashed border-warn-mark px-1.5 text-[11px] text-warn-text"
      >
        {mark.tag} ≠
      </span>
    )
  }
  return (
    <span className="rounded-[3px] border border-rule-strong px-1.5 text-[11px] text-ink-2">
      {mark.tag}
    </span>
  )
}

/** The working-copy badge, in warn amber. */
export function WorktreeBadge({ children = 'modified in working copy' }: { children?: ReactNode }) {
  return (
    <span className="rounded-[3px] bg-warn-wash px-1.5 py-px text-[11px] text-warn-text">
      {children}
    </span>
  )
}
