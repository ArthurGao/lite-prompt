import { useMutation, useQuery } from '@tanstack/react-query'
import { type ReactNode, useId, useRef, useState } from 'react'
import type {
  AssistAnswer,
  AssistInfo,
  AssistRequest,
  AssistResult,
  DraftSide,
  Issue,
  Side,
} from '@/client/types.gen'
import { BUTTON, Notice, TONES } from '@/components/ui'
import { ask, checkCode, forgetCode, readCode, saveCode } from '@/lib/assist'
import { useCopy } from '@/lib/copy'
import type { UseAsDraft } from '@/lib/draftBase'
import type { UseAsDraftResult } from '@/lib/drafts'
import { errorCode, errorMessage } from '@/lib/errors'
import { infoQuery } from '@/lib/queries'
import { useSpot } from '@/lib/spotlight'
import { ConfirmDialog } from './Dialog'

/** What the assistant reads: a known version, or a draft's text under its path label (design §21.3). */
export type AssistSide = Side | DraftSide

export type AssistPanelProps = {
  repoId: string
  at: string
  /** **Review this change** from `left` to `right`; at most one side a draft (design §21.6). */
  review?: { left: AssistSide; right: AssistSide }
  /** **Suggest improvements** on this version or draft. */
  improve?: AssistSide
  /** Scrolls the page's text to the first line holding `quote`; false when no line does. */
  onQuote?: (quote: string) => boolean
  /** **Use as draft** on an answer's rewrite: puts it into the draft it was written for (§21.6). */
  onUseAsDraft?: UseAsDraft
}

function isDraftSide(side: AssistSide | null | undefined): side is DraftSide {
  return side != null && 'text' in side
}

/**
 * The prompt assistant (design §20.7, §21.4): a narrow tab beside the diff, the text or the draft
 * until opened, then a panel with its buttons — **Review this change** on a compare, **Suggest
 * improvements** on a version, both on an edit draft — one structured answer, and one follow-up.
 * Served mode asks for an access code first; local mode needs none. Every model string is rendered
 * as text, never as HTML or Markdown (§20.2). Nothing shows when this viewer has no assistant
 * (`/api/info` says `assist: null`).
 */
export function AssistPanel(props: AssistPanelProps) {
  const info = useQuery(infoQuery())
  const assist = info.data?.assist
  return assist ? <Assistant assist={assist} {...props} /> : null
}

function intro({ review, improve }: AssistPanelProps): string {
  const parts: string[] = []
  if (review) {
    parts.push(
      isDraftSide(review.left) || isDraftSide(review.right)
        ? 'A model reads both sides and their diff, and says whether the change does what it means to.'
        : 'A model reads both versions, their diff and commit subjects, and says whether the change does what it means to.',
    )
  }
  if (improve) {
    parts.push(`A model reads this ${isDraftSide(improve) ? 'draft' : 'version'} and suggests how to write it better.`)
  }
  return parts.join(' ')
}

const LABEL = { review_change: 'Review this change', improve: 'Suggest improvements' } as const

/** A side as it names a subject: a draft by its label only, so typing in it keeps the answer. */
function sideIdentity(side: AssistSide | undefined): string[] | undefined {
  if (!side) return undefined
  return isDraftSide(side) ? [side.path, 'draft'] : [side.path, side.rev]
}

function Assistant({ assist, ...props }: AssistPanelProps & { assist: AssistInfo }) {
  const needsCode = assist.needs_code
  const [open, setOpen] = useState(false)
  // the accepted (or kept, not yet checked) code; never in a URL, a query key or the console
  const [code, setCode] = useState<string | null>(() => (needsCode ? readCode() : null))
  // calls left today: a check's count, then each answer's latest
  const [remaining, setRemaining] = useState<number | null>(null)
  const check = useMutation({
    mutationFn: checkCode,
    onSuccess: (access, sent) => {
      if (sent !== null) {
        saveCode(sent)
        setCode(sent)
      }
      setRemaining(access.remaining_today)
    },
    onError: (error, sent) => {
      if (sent !== null && errorCode(error) === 'assist_code_invalid') {
        forgetCode()
        setCode(null)
      }
    },
  })
  const ready = !needsCode || (code !== null && check.isSuccess)
  // the guide's "Show me" (hl=assist) on a version's text: the tab while closed, the panel once
  // open; the compare and draft pages have no spot
  const spot = useSpot('assist')

  const openPanel = () => {
    setOpen(true)
    if (check.isSuccess || check.isPending) return
    if (!needsCode) check.mutate(null)
    else if (code !== null) check.mutate(code)
  }
  const forget = () => {
    forgetCode()
    setCode(null)
    check.reset()
  }
  /** An ask refused for its code (revoked, or the server's list changed): forget it, ask again. */
  const refused = (error: unknown) => {
    if (needsCode && errorCode(error) === 'assist_code_invalid') forget()
  }

  // what each button sends, with the draft text as it is now; the routes rebuild the sides every
  // render, so the subject's identity (another version, other sides) is a string, and a new one
  // remounts Conversation — a draft's later edits do not
  const { at, review, improve } = props
  const requests: AssistRequest[] = []
  if (review) requests.push({ task: 'review_change', at, left: review.left, right: review.right })
  if (improve) requests.push({ task: 'improve', at, target: improve })
  const subjectKey = JSON.stringify([
    at,
    sideIdentity(review?.left),
    sideIdentity(review?.right),
    sideIdentity(improve),
  ])
  return (
    <>
      {!open && (
        <button
          type="button"
          aria-expanded={false}
          onClick={openPanel}
          className={`self-end rounded border border-rule-strong bg-raised px-2 py-1 text-ink-2 hover:bg-hover hover:text-ink lg:sticky lg:top-3 lg:self-start lg:px-1 lg:py-3 lg:[writing-mode:vertical-rl] ${spot}`}
        >
          Assistant
        </button>
      )}
      <aside
        aria-label="Assistant"
        hidden={!open}
        className={`flex flex-col gap-2.5 rounded-md border border-rule bg-surface p-3 lg:sticky lg:top-3 lg:max-h-[calc(100dvh-7rem)] lg:w-[22rem] lg:flex-none lg:overflow-y-auto ${open ? spot : ''}`}
      >
        <div className="flex items-center justify-between gap-2">
          <h2 className="m-0 text-[11px] font-semibold tracking-wider text-muted uppercase">Assistant</h2>
          <button type="button" aria-expanded={true} onClick={() => setOpen(false)} className={BUTTON}>
            Hide
          </button>
        </div>
        <p className="m-0 text-ink-2">{intro(props)} It only advises: nothing is written to the repository.</p>
        <Access
          needsCode={needsCode}
          ready={ready}
          checking={check.isPending}
          access={check.data}
          remaining={remaining}
          error={check.isError ? check.error : null}
          onCode={(entered) => check.mutate(entered)}
          onForget={forget}
        />
        <Conversation
          // a new subject (another version, other sides) starts with no answer
          key={subjectKey}
          repoId={props.repoId}
          requests={requests}
          code={code}
          ready={ready}
          onAnswer={(answer) => setRemaining(answer.remaining_today)}
          onRefused={refused}
          onQuote={props.onQuote}
          onUseAsDraft={props.onUseAsDraft}
        />
      </aside>
    </>
  )
}

/** Who is asking and how many calls are left today; served mode's code field and Forget code. */
function Access({
  needsCode,
  ready,
  checking,
  access,
  remaining,
  error,
  onCode,
  onForget,
}: {
  needsCode: boolean
  ready: boolean
  checking: boolean
  access: { name: string } | undefined
  remaining: number | null
  error: unknown
  onCode: (code: string) => void
  onForget: () => void
}) {
  const [entered, setEntered] = useState('')
  const field = useId()
  const failed = error !== null && <Notice tone="error">{errorMessage(error)}</Notice>
  if (checking) return <p className="m-0 text-muted">Checking the code…</p>
  if (ready && access && remaining !== null) {
    return (
      <div className="flex flex-wrap items-center gap-2">
        <span className="mono text-ink-2">{`${access.name} · ${remaining} left today`}</span>
        {needsCode && (
          <button type="button" onClick={onForget} className={`${BUTTON} ml-auto`}>
            Forget code
          </button>
        )}
      </div>
    )
  }
  if (!needsCode) return failed || null
  const trimmed = entered.trim() // a pasted code often carries spaces or a newline
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (!trimmed) return
        onCode(trimmed)
        setEntered('') // the code now lives only where it is checked and kept: Forget code empties it
      }}
      className="flex flex-col gap-1.5"
    >
      <label htmlFor={field} className="font-medium">
        Assistant code
      </label>
      <div className="flex gap-1.5">
        <input
          id={field}
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={entered}
          onChange={(e) => setEntered(e.target.value)}
          className="mono min-w-0 flex-1 rounded border border-rule-strong bg-raised px-1.5 py-0.5"
        />
        <button type="submit" disabled={!trimmed} className={BUTTON}>
          Use code
        </button>
      </div>
      <p className="m-0 text-[11px] text-muted">
        The demo’s owner gives out codes. This browser keeps yours until you forget it.
      </p>
      {failed}
    </form>
  )
}

/**
 * A follow-up to `answer`, the answer to `sent`: a stored answer by its id (design §20.9); an answer
 * on a draft, never stored, by resending what was asked — the draft text as it was then, not a
 * later edit — with the answer itself (§21.6).
 */
function followUpRequest(sent: AssistRequest, answer: AssistAnswer, question: string): AssistRequest {
  const { task, at } = sent
  if ([sent.left, sent.right, sent.target].some(isDraftSide)) {
    return { ...sent, follow_up: { first_answer: answer.result, question } }
  }
  return { task, at, follow_up: { answer_id: answer.answer_id, question } }
}

/** The buttons, the answer, and the one follow-up (design §20.7). */
function Conversation({
  repoId,
  requests,
  code,
  ready,
  onAnswer,
  onRefused,
  onQuote,
  onUseAsDraft,
}: {
  repoId: string
  requests: AssistRequest[]
  code: string | null
  ready: boolean
  onAnswer: (answer: AssistAnswer) => void
  onRefused: (error: unknown) => void
  onQuote?: (quote: string) => boolean
  onUseAsDraft?: UseAsDraft
}) {
  const [question, setQuestion] = useState('')
  // a second click or submit in the same task: the mutation's pending state reaches the page only
  // on the next render (TanStack notifies on a timeout), so these refs stop a second request
  const asking = useRef(false)
  const following = useRef(false)
  const withCode = (body: AssistRequest): AssistRequest => (code === null ? body : { ...body, code })
  const followUp = useMutation({
    mutationFn: ({ request }: { request: AssistRequest; asked: string }) => ask(repoId, withCode(request)),
    onSuccess: onAnswer,
    onError: onRefused,
    onSettled: () => {
      following.current = false
    },
  })
  // its variables are the request as sent (no code): what a draft's follow-up sends again
  const button = useMutation({
    mutationFn: (request: AssistRequest) => ask(repoId, withCode(request)),
    onMutate: () => {
      followUp.reset()
      setQuestion('')
    },
    onSuccess: onAnswer,
    onError: onRefused,
    onSettled: () => {
      asking.current = false
    },
  })
  const answer = button.data
  const sent = button.variables
  const asked = question.trim()
  return (
    <div className="flex flex-col gap-2.5">
      <div className="flex flex-wrap gap-1.5">
        {requests.map((request) => (
          <button
            key={request.task}
            type="button"
            disabled={!ready || button.isPending}
            onClick={() => {
              if (asking.current) return
              asking.current = true
              button.mutate(request)
            }}
            className={`${BUTTON} font-medium`}
          >
            {LABEL[request.task]}
          </button>
        ))}
      </div>
      {button.isPending && <Asking />}
      {button.isError && <Notice tone="error">{errorMessage(button.error)}</Notice>}
      {answer?.result && (
        <Answer
          key={answer.answer_id}
          answer={answer}
          result={answer.result}
          onQuote={onQuote}
          onUseAsDraft={onUseAsDraft}
        />
      )}
      {answer &&
        sent &&
        (followUp.isSuccess ? (
          <div className="flex flex-col gap-1.5 border-t border-rule pt-2.5">
            <p className="m-0 text-ink-2">
              <span className="text-muted">Follow-up: </span>
              <span>{followUp.variables.asked}</span>
            </p>
            <p className="m-0 break-words whitespace-pre-wrap">{followUp.data.text}</p>
            <p className="m-0 text-[11px] text-muted">Press the button again to start over</p>
          </div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault()
              if (!asked || !ready || following.current) return
              following.current = true
              followUp.mutate({ request: followUpRequest(sent, answer, asked), asked })
            }}
            className="flex flex-col gap-1.5 border-t border-rule pt-2.5"
          >
            <textarea
              aria-label="Follow-up question"
              placeholder="Ask a follow-up…"
              maxLength={1000}
              rows={2}
              value={question}
              disabled={followUp.isPending}
              onChange={(e) => setQuestion(e.target.value)}
              className="min-w-0 resize-y rounded border border-rule-strong bg-raised px-1.5 py-1"
            />
            <button
              type="submit"
              disabled={!asked || !ready || followUp.isPending}
              className={`${BUTTON} self-start`}
            >
              Ask
            </button>
            {followUp.isPending && <Asking />}
            {followUp.isError && <Notice tone="error">{errorMessage(followUp.error)}</Notice>}
          </form>
        ))}
    </div>
  )
}

/** Loading: a spinner and what is happening, never a spinner alone. */
function Asking() {
  return (
    <p role="status" className="m-0 flex items-center gap-2 text-ink-2">
      <span
        aria-hidden="true"
        className="size-3.5 flex-none rounded-full border-2 border-rule-strong border-t-ink motion-safe:animate-spin"
      />
      Asking the model… up to a minute
    </p>
  )
}

const VERDICT_TONE = { good: TONES.good, mixed: TONES.warn, problems: TONES.error } as const

const SEVERITY_TONE = { high: TONES.error, medium: TONES.warn, low: 'border-rule-strong text-ink-2' } as const

const CHIP = 'rounded-[3px] border px-1.5 text-[11px]'

/** A button's structured answer, every string as React text (design §20.2 anti-goal). */
function Answer({
  answer,
  result,
  onQuote,
  onUseAsDraft,
}: {
  answer: AssistAnswer
  result: AssistResult
  onQuote?: (quote: string) => boolean
  onUseAsDraft?: UseAsDraft
}) {
  const issues = result.issues ?? []
  const suggestions = result.suggestions ?? []
  const footer = [
    answer.cached ? 'cached' : null,
    answer.truncated.length > 0 ? `input shortened: ${answer.truncated.join(', ')}` : null,
    answer.model.id,
  ].filter((part) => part !== null)
  return (
    <div className="flex flex-col gap-2.5">
      {result.verdict && (
        <span className="flex items-center gap-1.5">
          <span className="text-muted">Verdict</span>
          <span data-testid="verdict" className={`${CHIP} font-medium ${VERDICT_TONE[result.verdict]}`}>
            {result.verdict}
          </span>
        </span>
      )}
      <p className="m-0 break-words whitespace-pre-wrap">{result.summary}</p>
      {issues.length > 0 && (
        <AnswerPart title="Issues">
          <ol aria-label="Issues" className="m-0 flex list-none flex-col gap-2 p-0">
            {issues.map((issue, i) => (
              <IssueItem key={i} issue={issue} onQuote={onQuote} />
            ))}
          </ol>
        </AnswerPart>
      )}
      {suggestions.length > 0 && (
        <AnswerPart title="Suggestions">
          <ul aria-label="Suggestions" className="m-0 flex list-disc flex-col gap-1 pl-4.5">
            {suggestions.map((suggestion, i) => (
              <li key={i} className="break-words whitespace-pre-wrap">
                {suggestion}
              </li>
            ))}
          </ul>
        </AnswerPart>
      )}
      {result.rewrite && <Rewrite text={result.rewrite} onUseAsDraft={onUseAsDraft} />}
      <p data-testid="answer-footer" className="m-0 text-[11px] text-muted" title={`model backend: ${answer.model.backend}`}>
        {footer.join(' · ')}
      </p>
    </div>
  )
}

function AnswerPart({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-1">
      <h3 className="m-0 text-[11px] font-semibold tracking-wider text-muted uppercase">{title}</h3>
      {children}
    </section>
  )
}

/** One issue; its quote, when there is one, scrolls the page's text to it, or says it is not there. */
function IssueItem({ issue, onQuote }: { issue: Issue; onQuote?: (quote: string) => boolean }) {
  const [missing, setMissing] = useState(false)
  const quote = issue.quote
  return (
    <li data-testid="issue" className="flex flex-col gap-1 rounded border border-rule bg-raised px-2 py-1.5">
      <span className="flex flex-wrap items-center gap-1.5">
        <span data-testid="severity" className={`${CHIP} ${SEVERITY_TONE[issue.severity]}`}>
          {issue.severity}
        </span>
        {quote &&
          (onQuote ? (
            <button
              type="button"
              title="Show it in the text"
              onClick={() => setMissing(!onQuote(quote))}
              className="mono max-w-full rounded-[3px] bg-canvas px-1 text-left break-words whitespace-pre-wrap text-ink underline-offset-2 hover:underline"
            >
              {quote}
            </button>
          ) : (
            <span className="mono max-w-full rounded-[3px] bg-canvas px-1 break-words whitespace-pre-wrap">
              {quote}
            </span>
          ))}
      </span>
      {missing && <span className="text-[11px] text-muted">not found in the text</span>}
      <p className="m-0 break-words whitespace-pre-wrap">{issue.problem}</p>
      <p className="m-0 break-words whitespace-pre-wrap text-ink-2">
        <span className="text-muted">Fix: </span>
        {issue.fix}
      </p>
    </li>
  )
}

/**
 * Why Use as draft did not put the rewrite in; nothing to say when it did or was declined. No
 * `too_large`: a rewrite is at most 12 000 characters (design §20.5), a draft 100 000.
 */
const NOT_USED: Partial<Record<UseAsDraftResult, string>> = {
  missing: 'This draft is no longer in this browser.',
  unavailable: 'Not saved: this browser cannot keep drafts.',
}

/** The suggested rewrite in a mono block, with Copy and, where the page has a draft for it, Use as draft. */
function Rewrite({ text, onUseAsDraft }: { text: string; onUseAsDraft?: UseAsDraft }) {
  const { copied, copy } = useCopy()
  // the open dialog's answer, while Use as draft waits for it
  const [asking, setAsking] = useState<((replace: boolean) => void) | null>(null)
  const [notUsed, setNotUsed] = useState<string | null>(null)
  const using = useRef(false) // one Use as draft at a time (a double click)
  const confirm = () => new Promise<boolean>((resolve) => setAsking(() => resolve))
  const settle = (replace: boolean) => {
    asking?.(replace)
    setAsking(null)
  }
  const use = async (apply: UseAsDraft) => {
    if (using.current) return
    using.current = true
    setNotUsed(null)
    try {
      setNotUsed(NOT_USED[await apply(text, confirm)] ?? null)
    } finally {
      using.current = false
    }
  }
  return (
    <AnswerPart title="Rewrite">
      <pre
        aria-label="Suggested rewrite"
        className="mono m-0 max-h-80 overflow-y-auto rounded border border-rule bg-raised px-2 py-1.5 break-words whitespace-pre-wrap"
      >
        {text}
      </pre>
      <span className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void copy(text)} className={BUTTON}>
          Copy
        </button>
        {onUseAsDraft && (
          <button
            type="button"
            title="Put this text into the prompt’s draft, kept only in this browser"
            onClick={() => void use(onUseAsDraft)}
            className={BUTTON}
          >
            Use as draft
          </button>
        )}
        {copied && (
          <span role="status" className="text-[11px] text-muted">
            {copied}
          </span>
        )}
      </span>
      {notUsed && <Notice tone="error">{notUsed}</Notice>}
      {asking && (
        <ConfirmDialog
          title="Replace the draft?"
          body="The prompt’s draft has edits. Its text is replaced by this rewrite, in this browser only."
          confirmLabel="Replace"
          onConfirm={() => settle(true)}
          onCancel={() => settle(false)}
        />
      )}
    </AnswerPart>
  )
}
