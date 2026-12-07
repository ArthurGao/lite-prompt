import { useMutation, useQuery } from '@tanstack/react-query'
import { type ReactNode, useId, useMemo, useRef, useState } from 'react'
import type { AssistAnswer, AssistInfo, AssistRequest, AssistResult, Issue, Side } from '@/client/types.gen'
import { BUTTON, Notice, TONES } from '@/components/ui'
import { ask, checkCode, forgetCode, readCode, saveCode } from '@/lib/assist'
import { useCopy } from '@/lib/copy'
import { errorCode, errorMessage } from '@/lib/errors'
import { infoQuery } from '@/lib/queries'

type Subject =
  | { task: 'review_change'; sides: { left: Side; right: Side }; target?: never }
  | { task: 'improve'; target: Side; sides?: never }

export type AssistPanelProps = Subject & {
  repoId: string
  at: string
  /** Scrolls the page's text to the first line holding `quote`; false when no line does. */
  onQuote?: (quote: string) => boolean
  /** P9c: starts a draft from an answer's rewrite (not offered yet). */
  onUseAsDraft?: (rewrite: string) => void
}

/**
 * The prompt assistant (design §20.7): a narrow tab beside the diff or the text until opened, then
 * a panel with one button — **Review this change** on a compare, **Suggest improvements** on a
 * version — one structured answer, and one follow-up. Served mode asks for an access code first;
 * local mode needs none. Every model string is rendered as text, never as HTML or Markdown (§20.2).
 * Nothing shows when this viewer has no assistant (`/api/info` says `assist: null`).
 */
export function AssistPanel(props: AssistPanelProps) {
  const info = useQuery(infoQuery())
  const assist = info.data?.assist
  return assist ? <Assistant assist={assist} {...props} /> : null
}

const INTRO = {
  review_change:
    'A model reads both versions, their diff and commit subjects, and says whether the change does what it means to.',
  improve: 'A model reads this version and suggests how to write it better.',
} as const

const LABEL = { review_change: 'Review this change', improve: 'Suggest improvements' } as const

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

  // primitives only: the routes rebuild the sides every render, and a new subject remounts Conversation
  const { task, at } = props
  const [left, right, target] = [props.sides?.left, props.sides?.right, props.target]
  const [leftPath, leftRev, rightPath, rightRev] = [left?.path, left?.rev, right?.path, right?.rev]
  const [targetPath, targetRev] = [target?.path, target?.rev]
  const subject = useMemo<AssistRequest>(
    () =>
      task === 'review_change'
        ? {
            task,
            at,
            left: { path: leftPath ?? '', rev: leftRev ?? '' },
            right: { path: rightPath ?? '', rev: rightRev ?? '' },
          }
        : { task, at, target: { path: targetPath ?? '', rev: targetRev ?? '' } },
    [task, at, leftPath, leftRev, rightPath, rightRev, targetPath, targetRev],
  )
  const subjectKey = useMemo(() => JSON.stringify(subject), [subject])
  return (
    <>
      {!open && (
        <button
          type="button"
          aria-expanded={false}
          onClick={openPanel}
          className="self-end rounded border border-rule-strong bg-raised px-2 py-1 text-ink-2 hover:bg-hover hover:text-ink lg:sticky lg:top-3 lg:self-start lg:px-1 lg:py-3 lg:[writing-mode:vertical-rl]"
        >
          Assistant
        </button>
      )}
      <aside
        aria-label="Assistant"
        hidden={!open}
        className="flex flex-col gap-2.5 rounded-md border border-rule bg-surface p-3 lg:sticky lg:top-3 lg:max-h-[calc(100dvh-7rem)] lg:w-[22rem] lg:flex-none lg:overflow-y-auto"
      >
        <div className="flex items-center justify-between gap-2">
          <h2 className="m-0 text-[11px] font-semibold tracking-wider text-muted uppercase">Assistant</h2>
          <button type="button" aria-expanded={true} onClick={() => setOpen(false)} className={BUTTON}>
            Hide
          </button>
        </div>
        <p className="m-0 text-ink-2">{INTRO[props.task]} It only advises: nothing is written anywhere.</p>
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
          subject={subject}
          code={code}
          ready={ready}
          onAnswer={(answer) => setRemaining(answer.remaining_today)}
          onRefused={refused}
          onQuote={props.onQuote}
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

/** The button, its answer, and the one follow-up (design §20.7). */
function Conversation({
  repoId,
  subject,
  code,
  ready,
  onAnswer,
  onRefused,
  onQuote,
}: {
  repoId: string
  subject: AssistRequest
  code: string | null
  ready: boolean
  onAnswer: (answer: AssistAnswer) => void
  onRefused: (error: unknown) => void
  onQuote?: (quote: string) => boolean
}) {
  const [question, setQuestion] = useState('')
  // a second click or submit in the same task: the mutation's pending state reaches the page only
  // on the next render (TanStack notifies on a timeout), so these refs stop a second request
  const asking = useRef(false)
  const following = useRef(false)
  const withCode = (body: AssistRequest): AssistRequest => (code === null ? body : { ...body, code })
  const followUp = useMutation({
    mutationFn: ({ answerId, asked }: { answerId: string; asked: string }) =>
      ask(
        repoId,
        withCode({
          task: subject.task,
          at: subject.at,
          follow_up: { answer_id: answerId, question: asked },
        }),
      ),
    onSuccess: onAnswer,
    onError: onRefused,
    onSettled: () => {
      following.current = false
    },
  })
  const button = useMutation({
    mutationFn: () => ask(repoId, withCode(subject)),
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
  const asked = question.trim()
  return (
    <div className="flex flex-col gap-2.5">
      <button
        type="button"
        disabled={!ready || button.isPending}
        onClick={() => {
          if (asking.current) return
          asking.current = true
          button.mutate()
        }}
        className={`${BUTTON} self-start font-medium`}
      >
        {LABEL[subject.task]}
      </button>
      {button.isPending && <Asking />}
      {button.isError && <Notice tone="error">{errorMessage(button.error)}</Notice>}
      {answer?.result && <Answer key={answer.answer_id} answer={answer} result={answer.result} onQuote={onQuote} />}
      {answer &&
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
              followUp.mutate({ answerId: answer.answer_id, asked })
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
}: {
  answer: AssistAnswer
  result: AssistResult
  onQuote?: (quote: string) => boolean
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
      {result.rewrite && <Rewrite text={result.rewrite} />}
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

/** The suggested rewrite in a mono block, with Copy. */
function Rewrite({ text }: { text: string }) {
  const { copied, copy } = useCopy()
  return (
    <AnswerPart title="Rewrite">
      <pre
        aria-label="Suggested rewrite"
        className="mono m-0 max-h-80 overflow-y-auto rounded border border-rule bg-raised px-2 py-1.5 break-words whitespace-pre-wrap"
      >
        {text}
      </pre>
      <span className="flex items-center gap-2">
        <button type="button" onClick={() => void copy(text)} className={BUTTON}>
          Copy
        </button>
        {copied && (
          <span role="status" className="text-[11px] text-muted">
            {copied}
          </span>
        )}
      </span>
    </AnswerPart>
  )
}
