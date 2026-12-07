import { type ReactNode, useEffect, useId, useRef } from 'react'
import { BUTTON, DESTRUCTIVE_BUTTON } from './ui'

/**
 * The app's confirmation (never `window.confirm`, frontend rule 7), on the native `<dialog>`
 * opened with `showModal()` as it mounts: the browser traps focus inside it and turns Escape into
 * `cancel`. Its owner mounts it while asking and unmounts it to close it; the dialog never closes
 * itself, it asks through the callbacks.
 */
export function ConfirmDialog({
  title,
  body,
  confirmLabel,
  onConfirm,
  onCancel,
}: {
  title: string
  body: ReactNode
  confirmLabel: string
  onConfirm: () => void
  onCancel: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (dialog && !dialog.open) dialog.showModal() // `open` already: StrictMode's second mount
  }, [])

  return (
    <dialog
      ref={ref}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault() // Escape: the owner decides whether to unmount it
        onCancel()
      }}
      className="m-auto w-[min(26rem,calc(100vw-2rem))] rounded border border-rule-strong bg-raised p-0 text-ink shadow-lg backdrop:bg-ink/30"
    >
      <div className="flex flex-col gap-3 px-4 py-3.5">
        <h2 id={titleId} className="m-0 text-[14px] font-semibold">
          {title}
        </h2>
        <div className="text-ink-2">{body}</div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onCancel} className={BUTTON}>
            Cancel
          </button>
          <button type="button" onClick={onConfirm} className={DESTRUCTIVE_BUTTON}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </dialog>
  )
}
