import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { type DraftBaseState, describeBase, useDraftBase } from '@/lib/draftBase'
import {
  DRAFT,
  type Draft,
  MAX_DRAFT_CHARS,
  discardDraft,
  draftEdited,
  saveDraft,
  withBaseNewlines,
} from '@/lib/drafts'
import { useCopy } from '@/lib/copy'
import { errorMessage } from '@/lib/errors'
import { spacedCount } from '@/lib/format'
import { draftAnalyzeQuery, draftDiffQuery, draftPatchMutation } from '@/lib/queries'
import { AssistPanel } from './AssistPanel'
import { ConfirmDialog } from './Dialog'
import { TokenDeltaText, TokenEstimate } from './TokenEstimate'
import { VariableChips, VariableDiffChips, parseErrorText } from './VariableChips'
import { BUTTON, DESTRUCTIVE_BUTTON, Notice } from './ui'

/** Pause after the last keystroke before the draft is saved and re-analysed (design §21.2). */
const SETTLE_MS = 500

/** Hands `text` to the browser as a file download. */
function downloadFile(name: string, text: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 0)
}

/** The file name a download gets: the path's last part, or a code prompt's symbol. */
function fileName(label: string, code: boolean): string {
  if (code) return `${label.slice(label.indexOf('#') + 1).replace(/[^\w.@-]/g, '_')}.txt`
  return label.slice(label.lastIndexOf('/') + 1)
}

type Problem = { result: 'too_large' | 'unavailable'; length: number }

function problemText(problem: Problem): string {
  if (problem.result === 'unavailable') return 'Not saved: this browser cannot keep drafts.'
  const cap = spacedCount(MAX_DRAFT_CHARS)
  return `Not saved: drafts are at most ${cap} characters (this one has ${spacedCount(problem.length)}).`
}

/** Rows of a text that does not wrap: one more than its line feeds. */
function lineCount(text: string): number {
  let lines = 1
  for (let i = 0; i < text.length; i += 1) if (text.charCodeAt(i) === 10) lines += 1
  return lines
}

/**
 * Saves `value` through `save` once it has rested for `SETTLE_MS`, and at once when the page goes
 * away or the editor closes (design §21.1: never lost without the visitor's action). `unsaved`: the
 * first value is not stored yet (a draft made just now), so it is saved as the editor opens.
 * Returns the value last settled (what the footer analyses) and `stop`, after which nothing is saved.
 */
function useDraftAutosave(value: string, save: (text: string) => void, unsaved: boolean) {
  const [settled, setSettled] = useState(value)
  const pending = useRef<string | null>(unsaved ? value : null) // typed, not saved yet
  const handled = useRef(value) // the last value pending or saved
  const stopped = useRef(false)
  const saveRef = useRef(save)
  useEffect(() => {
    saveRef.current = save
  }, [save])

  const flush = useCallback(() => {
    const text = pending.current
    pending.current = null
    if (text !== null && !stopped.current) saveRef.current(text)
  }, [])

  useEffect(() => {
    flush() // an unsaved first value
    window.addEventListener('pagehide', flush)
    return () => {
      window.removeEventListener('pagehide', flush)
      flush()
    }
  }, [flush])

  useEffect(() => {
    if (value === handled.current) return
    handled.current = value
    pending.current = value
    const timer = setTimeout(() => {
      flush()
      setSettled(value)
    }, SETTLE_MS)
    return () => clearTimeout(timer)
  }, [value, flush])

  const stop = useCallback(() => {
    stopped.current = true
  }, [])
  return { settled, stop }
}

/** Why a draft's base cannot be compared or patched against; the editor and the compare page say it alike. */
export function BaseProblems({ base }: { base: DraftBaseState }) {
  return (
    <>
      {base.gone && base.newest === undefined && (
        <Notice tone="error">No version of this prompt is left to compare or patch against.</Notice>
      )}
      {base.versionsError && (
        <Notice tone="error">Cannot read this prompt’s versions: {errorMessage(base.versionsError)}</Notice>
      )}
      {base.contentError && (
        <Notice tone="error">Cannot read the base version: {errorMessage(base.contentError)}</Notice>
      )}
    </>
  )
}

/**
 * The editor of one draft (design §21.4): mono textarea with line numbers, the "only in this
 * browser" banner, a live footer (≈ tokens, variables against the base) and Compare with base,
 * Copy, Download, Download patch and Discard. Text is saved 500 ms after the last keystroke, and
 * when the page goes away; a failed save keeps the text on screen and says why.
 *
 * Beside it the assistant (§21.4, §21.6): Suggest improvements on the draft, and on an edit draft
 * Review this change from its base; both send the text as typed now, in the base's newline style.
 * Use as draft puts a rewrite straight into this editor (asking first when the draft has edits).
 *
 * `label` is the prompt's id for an edit (a code prompt's `path#symbol` id makes the analysis
 * read placeholders) or the typed path for a new prompt. `create` saves `initial` on open.
 */
export function DraftEditor({
  repoId,
  at,
  storageKey,
  initial,
  create,
  label,
  code,
  onDiscarded,
}: {
  repoId: string
  at: string
  storageKey: string
  initial: Draft
  create: boolean
  label: string
  code: boolean
  onDiscarded: () => void
}) {
  const [text, setText] = useState(initial.text)
  const [problem, setProblem] = useState<Problem | null>(null)
  const [confirming, setConfirming] = useState(false)
  const { copied, copy } = useCopy()
  const gutter = useRef<HTMLPreElement>(null)
  const { base, created } = initial

  const save = useCallback(
    (next: string) => {
      const result = saveDraft(storageKey, { text: next, base, created, updated: new Date().toISOString() })
      setProblem(result === 'saved' ? null : { result, length: next.length })
    },
    [storageKey, base, created],
  )
  const { settled, stop } = useDraftAutosave(text, save, create)

  // the version the server compares and patches against (design §21.2)
  const baseState = useDraftBase(repoId, at, base)
  const { versions, newest, gone, known, baseText, broken, unread } = baseState
  // what the server is sent: the draft in its base's newline style
  const typed = useMemo(() => withBaseNewlines(text, baseText), [text, baseText])
  const settledSent = useMemo(() => withBaseNewlines(settled, baseText), [settled, baseText])
  /** `git apply` refuses a patch with no hunk: nothing to download while the draft is its base. */
  const unchanged = baseText !== null && typed === baseText
  const analysable = settled.length <= MAX_DRAFT_CHARS
  // a new prompt: its own tokens and variables; an edit: the server's compare with its base
  const analysis = useQuery({
    ...draftAnalyzeQuery(repoId, at, label, settled),
    enabled: base === null && analysable,
    placeholderData: keepPreviousData,
  })
  const comparison = useQuery({
    ...draftDiffQuery(repoId, at, known ?? undefined, { side: 'right', path: label, text: settledSent }, false),
    enabled: baseText !== null && analysable,
    placeholderData: keepPreviousData,
  })
  const patch = useMutation(draftPatchMutation(repoId))
  const name = fileName(label, code)
  const lines = useMemo(() => lineCount(text), [text])
  const numbers = useMemo(() => Array.from({ length: lines }, (_, i) => i + 1).join('\n'), [lines])
  const drafted = { path: label, text: typed }
  const rewriteHere = async (rewrite: string, confirm: () => Promise<boolean>) => {
    if (draftEdited(text, base, baseText) && !(await confirm())) return 'cancelled' as const
    setText(rewrite) // saved as any edit is
    return 'saved' as const
  }

  return (
    <div className="flex flex-col gap-3 lg:flex-row lg:items-start">
      <div className="flex min-w-0 flex-1 flex-col gap-2.5">
        <Notice tone="warn">
          <span>Draft — only in this browser, not in git</span>
        </Notice>
        {gone && <Notice tone="warn">{describeBase(base, versions)}</Notice>}
        <BaseProblems base={baseState} />
        <div className="flex flex-wrap items-center gap-2">
          {base !== null && (
            <Link
              to="/repos/$repoId/compare"
              params={{ repoId }}
              search={{
                at,
                left_path: base.path,
                left_rev: known?.rev ?? base.rev,
                right_path: base.path,
                right_rev: DRAFT,
                view: 'split' as const,
                full: 0 as const,
              }}
              className={BUTTON}
            >
              Compare with base
            </Link>
          )}
          <button type="button" onClick={() => void copy(text)} className={BUTTON}>
            Copy
          </button>
          <button
            type="button"
            onClick={() => downloadFile(name, code ? text : typed, 'text/plain')}
            disabled={unread && !broken && !code}
            className={BUTTON}
          >
            Download
          </button>
          {broken && !code && <span className="text-muted">Download gives the text as typed (LF newlines).</span>}
          {code ? (
            <span className="text-muted">No patch for a prompt in code: its draft exports the text only.</span>
          ) : (
            <button
              type="button"
              onClick={() =>
                patch.mutate(
                  { at, base: known ?? null, path: label, text: typed },
                  { onSuccess: (diff) => downloadFile(`${name}.patch`, diff, 'text/x-diff') },
                )
              }
              disabled={unread || unchanged || patch.isPending}
              className={BUTTON}
            >
              Download patch
            </button>
          )}
          {!code && unchanged && <span className="text-muted">no changes against the base</span>}
          {!code && gone && newest && (
            <span className="text-muted">against the newest version (v{newest.number})</span>
          )}
          <span className="flex-1" />
          <button type="button" onClick={() => setConfirming(true)} className={DESTRUCTIVE_BUTTON}>
            Discard
          </button>
        </div>
        {copied && (
          <p role="status" className="m-0 text-ink-2">
            {copied}
          </p>
        )}
        {problem && <Notice tone="error">{problemText(problem)}</Notice>}
        {patch.isError && <Notice tone="error">Cannot make the patch: {errorMessage(patch.error)}</Notice>}
        <div className="flex max-h-[70vh] min-h-[20rem] overflow-hidden rounded border border-rule bg-raised">
          {/* line numbers; the textarea does not wrap, so line n is row n */}
          <pre
            ref={gutter}
            aria-hidden="true"
            className="mono m-0 flex-none overflow-hidden border-r border-rule bg-surface px-2 py-2 text-right leading-[18px] text-muted select-none"
          >
            {numbers}
          </pre>
          <textarea
            aria-label="Draft text"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onScroll={(e) => {
              if (gutter.current) gutter.current.scrollTop = e.currentTarget.scrollTop
            }}
            // a draft made just now (New draft, the first Edit) is there to be typed in; a draft
            // reopened (reload, back, the Drafts list) leaves the focus where the page puts it
            autoFocus={create}
            wrap="off"
            spellCheck={false}
            className="mono min-w-0 flex-1 resize-none bg-raised px-2.5 py-2 leading-[18px] whitespace-pre text-ink outline-none"
          />
        </div>
        <div
          role="group"
          aria-label="Draft analysis"
          className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-ink-2"
        >
          {!analysable ? (
            <span className="text-muted">too long to analyse</span>
          ) : broken ? (
            <TokenEstimate tokens={{ estimate: null, reason: 'the base version cannot be read' }} />
          ) : analysis.data ? (
            <TokenEstimate tokens={analysis.data.tokens} />
          ) : comparison.data ? (
            <TokenDeltaText delta={comparison.data.tokens} />
          ) : (base === null ? analysis : comparison).isError ? (
            <span className="text-del-text">
              Cannot analyse the draft: {errorMessage((base === null ? analysis : comparison).error)}
            </span>
          ) : (
            <span className="text-muted">counting tokens…</span>
          )}
          {analysable && analysis.data?.variables && (
            <>
              <span className="text-rule-strong">|</span>
              <VariableChips variables={analysis.data.variables} />
            </>
          )}
          {analysable && !broken && comparison.data?.variables && (
            <>
              <span className="text-rule-strong">|</span>
              {comparison.data.variables.right_error ? (
                <span className="text-warn-text">
                  template does not parse ({parseErrorText(comparison.data.variables.right_error)})
                </span>
              ) : (
                <VariableDiffChips diff={comparison.data.variables} />
              )}
            </>
          )}
        </div>
        {confirming && (
          <ConfirmDialog
            title="Discard this draft?"
            body="Its text is removed from this browser. The repository is not changed."
            confirmLabel="Discard"
            onCancel={() => setConfirming(false)}
            onConfirm={() => {
              stop()
              discardDraft(storageKey)
              setConfirming(false)
              onDiscarded()
            }}
          />
        )}
      </div>
      <AssistPanel
        repoId={repoId}
        at={at}
        // an edit draft's buttons wait for its base text: the text goes in the base's newlines, and
        // both buttons appear at once, so an answer is never dropped by Review this change
        // appearing later; a base that cannot be read leaves Suggest improvements on the text as typed
        improve={unread && !broken ? undefined : drafted}
        // new-prompt drafts have no base to review against (§21.6)
        review={known && baseText !== null ? { left: known, right: drafted } : undefined}
        onUseAsDraft={rewriteHere}
      />
    </div>
  )
}
