import { useQuery } from '@tanstack/react-query'
import { Link, createFileRoute } from '@tanstack/react-router'
import { type ReactNode, useId } from 'react'
import type { AppInfo, RepoSummary } from '@/client/types.gen'
import { LoadError } from '@/components/ui'
import { duration } from '@/lib/format'
import { type AssistMode, type ShowMe, assistMode, guideLinks } from '@/lib/guide'
import { infoQuery, promptsQuery, reposQuery } from '@/lib/queries'

export const Route = createFileRoute('/guide')({ component: Guide })

/**
 * "How to use": seven short steps, in the order a visitor meets things: open, read, compare, then
 * draft and ask the assistant (both build on versions and compares), and the keys last as a
 * reference. Each "Show me" link opens the first listed repository (the demo) at the place the
 * step talks about, with that control highlighted (`hl`, lib/spotlight.ts).
 */
function Guide() {
  const info = useQuery(infoQuery()).data
  const repos = useQuery(reposQuery())
  const demo = repos.data?.[0]
  const prompts = useQuery({
    ...promptsQuery(demo?.repo_id ?? '', demo?.sha ?? ''),
    enabled: demo !== undefined,
  })
  // links wait for the prompt list; without one they still open the repo, at its first prompt
  const assist = assistMode(info)
  const links = demo && !prompts.isPending ? guideLinks(prompts.data?.prompts ?? [], assist) : undefined
  const show = (to: ShowMe | undefined, what: string) =>
    demo && to ? <ShowMeLink demo={demo} to={to} what={what} /> : null

  return (
    <article aria-labelledby="guide-title" className="mx-auto w-full max-w-[760px] px-4 py-6">
      <h1 id="guide-title" className="m-0 text-[18px] font-semibold tracking-tight">
        How to use lite-prompt
      </h1>
      <p className="mt-1.5 text-ink-2">
        lite-prompt shows the AI prompts kept in a git repository: every version that reached the main
        branch, and what changed between any two. It only reads; it never changes the repository.
      </p>
      {repos.isError ? (
        <LoadError what="the repositories" error={repos.error} />
      ) : repos.isSuccess && !demo ? (
        <p className="mt-1.5 text-muted">No repository is listed yet, so the steps have no “Show me” links.</p>
      ) : (
        demo && (
          <p className="mt-1.5 text-muted">
            “Show me” opens <span className="text-ink-2">{demo.name}</span>, the first repository listed,
            and outlines the control the step is about.
          </p>
        )
      )}

      <Step title="1. Open a repository" showMe={show(links?.open, `open ${demo?.name}`)}>
        <OpenStep info={info} />
      </Step>

      <Step
        title="2. The prompts pane"
        showMe={
          <>
            {show(links?.prompts, 'the prompts pane')}
            {show(links?.uncertain, 'the "Show uncertain" toggle')}
          </>
        }
      >
        <p>
          The left pane lists the prompts. A prompt file shows how many versions it has (
          <Mono>3v</Mono>), how long ago it last changed and its latest release tag.
        </p>
        <p>
          Prompts written as strings in code are grouped under their source file, each with its language,
          its line (<Mono>L42</Mono>), a score from 0 to 1, and how it was found:
        </p>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5">
          <dt>
            <Mono>static</Mono>
          </dt>
          <dd className="m-0">the code’s own signals: the names, where the string is sent, its shape</dd>
          <dt>
            <Mono>model</Mono>
          </dt>
          <dd className="m-0">confirmed by a model review</dd>
          <dt>
            <Mono className="text-warn-text">uncertain</Mono>
          </dt>
          <dd className="m-0">not confirmed; hidden until you press “Show uncertain”</dd>
        </dl>
        <p>
          Click a prompt to read its text. For a prompt in code, open “Code around it” to see the lines
          around the string.
        </p>
      </Step>

      <Step title="3. Versions" showMe={show(links?.versions, 'the versions')}>
        <p>
          The middle pane lists the selected prompt’s versions, newest first: one for each change that
          reached the main branch (a merged pull request counts once), with the release tags that contain
          it. Click a version to read its text.
        </p>
      </Step>

      <Step title="4. Compare two versions" showMe={show(links?.compare, 'the L and R buttons')}>
        <p>
          Press <Pick side="L" /> on one version and <Pick side="R" /> on another, then “Compare vA → vB”.
        </p>
        <p>
          The diff shows side by side or unified. Removed words are{' '}
          <del className="rounded-[2px] bg-del-word px-0.5 text-ink no-underline">orange</del>, added words{' '}
          <ins className="rounded-[2px] bg-ins-word px-0.5 text-ink no-underline">blue</ins>. Above it: the
          template variables added or removed, and the token estimate before and after.
        </p>
      </Step>

      <Step
        title="5. Edit a prompt as a draft"
        showMe={
          <>
            {show(links?.edit, 'the Edit button')}
            {show(links?.newDraft, 'the New draft button')}
          </>
        }
      >
        <p>
          Press “Edit” on a version to change its text, or “New draft” at the top of the prompts pane to
          start a new prompt file. A draft lives only in this browser, never in git: it is saved as you
          type and stays until you press “Discard”.
        </p>
        <p>
          The versions pane lists it as a “Draft” row with its own <Pick side="L" /> / <Pick side="R" />,
          so you can compare it with any version. Take it with you through “Copy”, “Download”, or
          “Download patch” — a file that <Mono>git apply</Mono> applies to your own clone.
        </p>
      </Step>

      <Step title="6. Ask the assistant" showMe={show(links?.assist, 'the Assistant tab')}>
        <AssistStep mode={assist} />
      </Step>

      <Step title="7. Keys" showMe={show(links?.keys, 'the keys')}>
        <p>
          <Kbd>J</Kbd> / <Kbd>K</Kbd> move to the next older / newer version. <Pick side="L" /> /{' '}
          <Pick side="R" /> are the buttons on each version that pick the two sides of a compare.
        </p>
      </Step>
    </article>
  )
}

function Step({ title, showMe, children }: { title: string; showMe: ReactNode; children: ReactNode }) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="mt-5 border-t border-rule pt-4">
      <h2 id={id} className="m-0 mb-1.5 text-[14px] font-semibold">
        {title}
      </h2>
      <div className="flex flex-col gap-1.5 text-ink-2">{children}</div>
      {showMe && <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">{showMe}</div>}
    </section>
  )
}

function OpenStep({ info }: { info: AppInfo | undefined }) {
  const limits = info?.limits
  return (
    <>
      <p>Pick a repository from the list on the start page.</p>
      {info?.can_open ? (
        <p>
          Or type a public GitHub repository — <Mono>owner/repo</Mono> or its URL
          {info.open_kinds.includes('local') && ', or a path on this computer'} — in the box at the top and
          press Open. lite-prompt clones it once, then reads its history.
        </p>
      ) : (
        info && <p>This viewer shows a fixed set of repositories; it cannot open others.</p>
      )}
      {info?.can_open && limits && (
        <p>
          Limits here: public repositories only (a private one is not found), up to {limits.max_clone_mb} MB,
          a clone is stopped after {duration(limits.clone_timeout_s)}, {limits.opens_per_ip_per_hour} opens
          per hour from one address, and at most {limits.max_repos} opened repositories are kept — the least
          recently opened is removed first.
        </p>
      )}
    </>
  )
}

/** What the assistant step says about access, per mode. */
const ASSIST_ACCESS: Record<AssistMode, string> = {
  none: 'This viewer has no assistant switched on.',
  code: 'Here it needs an access code from the owner, who gives them out. Paste it in the panel once; this browser keeps it until you press “Forget code”.',
  nocode: 'Here it needs no code.',
}

function AssistStep({ mode }: { mode: AssistMode | undefined }) {
  return (
    <>
      <p>
        Open the “Assistant” tab beside a compare, a version’s text or a draft. “Review this change” says
        whether a change does what it means to; “Suggest improvements” says how to write a version or a
        draft better. You can ask one follow-up, and clicking an issue’s quote marks the line it is about.
        “Use as draft” puts the suggested rewrite into a draft, to edit before you use it.
      </p>
      <p>It only advises: nothing is written to the repository.</p>
      {mode && <p>{ASSIST_ACCESS[mode]}</p>}
    </>
  )
}

function ShowMeLink({ demo, to, what }: { demo: RepoSummary; to: ShowMe; what: string }) {
  return (
    <Link
      to="/repos/$repoId"
      params={{ repoId: demo.repo_id }}
      search={{ at: demo.sha, path: to.path, hl: to.hl }}
      // the visible words start the name (WCAG "label in name"); the rest says where it goes
      aria-label={`Show me: ${what}`}
      className="font-medium text-ink underline underline-offset-2 hover:text-ins-text"
    >
      Show me{to.label && ` “${to.label}”`} →
    </Link>
  )
}

function Mono({ children, className = '' }: { children: ReactNode; className?: string }) {
  return <span className={`mono rounded-[3px] border border-rule bg-raised px-1 ${className}`}>{children}</span>
}

function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="mono rounded-[3px] border border-rule-strong bg-raised px-1 text-[11px] text-ink">
      {children}
    </kbd>
  )
}

/** The L / R pick buttons as drawn in the versions pane. */
function Pick({ side }: { side: 'L' | 'R' }) {
  const tone = side === 'L' ? 'border-del-mark text-del-text' : 'border-ins-mark text-ins-text'
  return (
    <span className={`rounded-[3px] border px-1 text-[11px] leading-4 font-semibold ${tone}`}>{side}</span>
  )
}
