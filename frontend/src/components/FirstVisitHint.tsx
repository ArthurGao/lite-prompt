import { Link } from '@tanstack/react-router'

/** The repo page's first-visit hint, at the top of the versions pane, until dismissed. */
export function FirstVisitHint({ onDismiss }: { onDismiss: () => void }) {
  return (
    <div
      role="note"
      aria-label="Hint"
      className="mx-3.5 mb-2 flex items-start gap-2 rounded border border-rule bg-raised px-2.5 py-1.5 text-[12px] text-ink-2"
    >
      <p className="m-0 min-w-0 flex-1">
        New here? Press <strong className="font-semibold text-del-text">L</strong> on one version and{' '}
        <strong className="font-semibold text-ins-text">R</strong> on another, then Compare.{' '}
        <Link to="/guide" className="whitespace-nowrap text-ink underline underline-offset-2">
          How to use →
        </Link>
      </p>
      <button
        type="button"
        aria-label="Dismiss the hint"
        title="Dismiss"
        onClick={onDismiss}
        className="-mr-1 flex-none rounded px-1 leading-5 text-muted hover:bg-hover hover:text-ink"
      >
        ×
      </button>
    </div>
  )
}
