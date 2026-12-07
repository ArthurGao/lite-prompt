import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import { StrictMode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConfirmDialog } from './Dialog'

afterEach(() => vi.restoreAllMocks())

function renderDialog() {
  const onConfirm = vi.fn()
  const onCancel = vi.fn()
  const view = render(
    <ConfirmDialog
      title="Discard this draft?"
      body="Its text is removed from this browser."
      confirmLabel="Discard"
      onConfirm={onConfirm}
      onCancel={onCancel}
    />,
  )
  return { onConfirm, onCancel, ...view }
}

describe('ConfirmDialog', () => {
  it('opens as a modal dialog with its title, body and buttons', () => {
    renderDialog()
    const dialog = screen.getByRole('dialog', { name: 'Discard this draft?' })
    expect(dialog.tagName).toBe('DIALOG')
    expect(dialog).toHaveAttribute('open')
    expect(dialog.textContent).toBe('Discard this draft?Its text is removed from this browser.CancelDiscard')
  })

  it('opens as a modal once as it mounts (StrictMode too) and is gone once its owner unmounts it', () => {
    const showModal = vi.spyOn(HTMLDialogElement.prototype, 'showModal')
    const { unmount } = render(
      <StrictMode>
        <ConfirmDialog title="Discard this draft?" body="b" confirmLabel="Discard" onConfirm={vi.fn()} onCancel={vi.fn()} />
      </StrictMode>,
    )
    expect(showModal).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('dialog', { name: 'Discard this draft?' })).toHaveAttribute('open')
    unmount()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('calls onConfirm only for the confirm button', () => {
    const { onConfirm, onCancel } = renderDialog()
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }))
    expect(onConfirm).toHaveBeenCalledTimes(1)
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('calls onCancel only for the cancel button', () => {
    const { onConfirm, onCancel } = renderDialog()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onCancel).toHaveBeenCalledTimes(1)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('cancels on Escape (the dialog’s cancel event) and keeps the closing to its owner', () => {
    const { onConfirm, onCancel } = renderDialog()
    const dialog = screen.getByRole('dialog')
    // a browser fires `cancel` on the open modal dialog when Escape is pressed
    const escape = createEvent('cancel', dialog, { bubbles: false, cancelable: true })
    fireEvent(dialog, escape)
    expect(onCancel).toHaveBeenCalledTimes(1)
    expect(onConfirm).not.toHaveBeenCalled()
    // the browser's own close is prevented: `open` stays the owner's state
    expect(escape.defaultPrevented).toBe(true)
  })
})
