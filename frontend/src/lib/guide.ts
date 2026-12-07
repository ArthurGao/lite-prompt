import type { AppInfo, PromptSummary } from '@/client/types.gen'
import { isCode, isUncertain } from '@/lib/prompts'
import type { Spot } from '@/lib/spotlight'

/**
 * Where a guide step's "Show me" link opens the demo repo: a prompt (by id) and a highlight.
 * `label`: the words the link adds after "Show me" when its step has two links.
 */
export type ShowMe = { path?: string; hl: Spot; label?: string }

/** How this viewer offers the assistant: not at all, behind an access code, or without one. */
export type AssistMode = 'none' | 'code' | 'nocode'

/** The assistant's mode from `/api/info`; undefined until it has answered. */
export function assistMode(info: AppInfo | undefined): AssistMode | undefined {
  if (!info) return undefined
  if (!info.assist) return 'none'
  return info.assist.needs_code ? 'code' : 'nocode'
}

export type GuideLinks = {
  open: ShowMe
  prompts: ShowMe
  /** Only when the demo repo has uncertain prompts, so the toggle exists. */
  uncertain?: ShowMe
  versions: ShowMe
  compare: ShowMe
  /** The Edit link on a version, and the New draft button in the prompts pane. */
  edit: ShowMe
  newDraft: ShowMe
  /** The Assistant tab beside a version's text; only when the viewer has an assistant. */
  assist?: ShowMe
  keys: ShowMe
}

/**
 * The guide's "Show me" targets in the demo repo's prompts: steps 3–5 need a prompt with two
 * versions to compare — a code prompt when there is one, else any; uncertain ones are skipped, as
 * the pane hides them. Step 2 points at a listed code prompt, or at the pane without one. The drafts
 * and assistant steps open that same prompt's newest version, where Edit and the Assistant tab are;
 * the assistant's link only once `assist` says this viewer has one.
 */
export function guideLinks(prompts: PromptSummary[], assist: AssistMode | undefined): GuideLinks {
  const listed = prompts.filter((p) => !isUncertain(p))
  const twoVersions = listed.filter((p) => p.versions >= 2)
  const code = (twoVersions.find(isCode) ?? listed.find(isCode))?.id
  const demo = (twoVersions.find(isCode) ?? twoVersions[0])?.id
  return {
    open: { hl: 'prompts' },
    prompts: code === undefined ? { hl: 'prompts' } : { path: code, hl: 'code' },
    uncertain: prompts.some(isUncertain) ? { hl: 'uncertain', label: 'Show uncertain' } : undefined,
    versions: { path: demo, hl: 'versions' },
    compare: { path: demo, hl: 'lr' },
    edit: { path: demo, hl: 'edit' },
    newDraft: { hl: 'newdraft', label: 'New draft' },
    assist: assist === 'code' || assist === 'nocode' ? { path: demo, hl: 'assist' } : undefined,
    keys: { path: demo, hl: 'versions' },
  }
}
