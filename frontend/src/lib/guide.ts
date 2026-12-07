import type { PromptSummary } from '@/client/types.gen'
import { isCode, isUncertain } from '@/lib/prompts'
import type { Spot } from '@/lib/spotlight'

/** Where a guide step's "Show me" link opens the demo repo: a prompt (by id) and a highlight. */
export type ShowMe = { path?: string; hl: Spot }

export type GuideLinks = {
  open: ShowMe
  prompts: ShowMe
  /** Only when the demo repo has uncertain prompts, so the toggle exists. */
  uncertain?: ShowMe
  versions: ShowMe
  compare: ShowMe
  keys: ShowMe
}

/**
 * The guide's "Show me" targets in the demo repo's prompts: steps 3–5 need a prompt with two
 * versions to compare — a code prompt when there is one, else any; uncertain ones are skipped, as
 * the pane hides them. Step 2 points at a listed code prompt, or at the pane without one.
 */
export function guideLinks(prompts: PromptSummary[]): GuideLinks {
  const listed = prompts.filter((p) => !isUncertain(p))
  const twoVersions = listed.filter((p) => p.versions >= 2)
  const code = (twoVersions.find(isCode) ?? listed.find(isCode))?.id
  const demo = (twoVersions.find(isCode) ?? twoVersions[0])?.id
  return {
    open: { hl: 'prompts' },
    prompts: code === undefined ? { hl: 'prompts' } : { path: code, hl: 'code' },
    uncertain: prompts.some(isUncertain) ? { hl: 'uncertain' } : undefined,
    versions: { path: demo, hl: 'versions' },
    compare: { path: demo, hl: 'lr' },
    keys: { path: demo, hl: 'versions' },
  }
}
