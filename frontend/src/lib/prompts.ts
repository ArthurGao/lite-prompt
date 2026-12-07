import type { PromptSummary, Version } from '@/client/types.gen'

/*
 * Prompt files and prompts found as strings in code (design §18). A prompt is selected, queried,
 * compared and put in the URL by its `id`: a prompt file's path, or `path#symbol[@n]` in code.
 */

export type Language = NonNullable<PromptSummary['language']>

export const LANGUAGE_LABEL: Record<Language, string> = {
  csharp: 'C#',
  python: 'Python',
  typescript: 'TS',
  javascript: 'JS',
}

export function isCode(prompt: PromptSummary): boolean {
  return prompt.kind === 'code'
}

export function isUncertain(prompt: PromptSummary): boolean {
  return prompt.detected_by === 'uncertain'
}

export function splitPath(path: string): { dir: string; base: string } {
  const cut = path.lastIndexOf('/')
  return cut < 0 ? { dir: '', base: path } : { dir: path.slice(0, cut), base: path.slice(cut + 1) }
}

/** The symbol, or the part of the id after the file when the API has none. */
export function fullSymbol(prompt: PromptSummary): string {
  if (prompt.symbol) return prompt.symbol
  const cut = prompt.id.indexOf('#')
  return cut < 0 ? prompt.id : prompt.id.slice(cut + 1)
}

/** The last two segments of the symbol (`Method.variable`), short enough for the 220 px pane. */
export function shortSymbol(prompt: PromptSummary): string {
  return fullSymbol(prompt).split('.').slice(-2).join('.')
}

/** The static score as shown on a chip: two decimals, never rounded into another meaning. */
export function confidenceLabel(confidence: number | null | undefined): string | undefined {
  return confidence == null ? undefined : confidence.toFixed(2)
}

/** A row in the prompts pane: a prompt file, or a source file holding code prompts. */
export type PromptGroup =
  | { kind: 'file'; prompt: PromptSummary }
  | { kind: 'code'; path: string; language: PromptSummary['language']; prompts: PromptSummary[] }

/** Groups code prompts by their file, in the order the API lists them; prompt files stay rows. */
export function groupPrompts(prompts: PromptSummary[]): PromptGroup[] {
  const groups: PromptGroup[] = []
  const byPath = new Map<string, Extract<PromptGroup, { kind: 'code' }>>()
  for (const prompt of prompts) {
    if (!isCode(prompt)) {
      groups.push({ kind: 'file', prompt })
      continue
    }
    let group = byPath.get(prompt.path)
    if (!group) {
      group = { kind: 'code', path: prompt.path, language: prompt.language, prompts: [] }
      byPath.set(prompt.path, group)
      groups.push(group)
    }
    group.prompts.push(prompt)
  }
  return groups
}

/** Case-insensitive substring match on path, symbol and id. */
export function matchesFilter(prompt: PromptSummary, needle: string): boolean {
  if (!needle) return true
  return [prompt.path, prompt.symbol ?? '', prompt.id].some((s) => s.toLowerCase().includes(needle))
}

/** The version with this `rev` in a prompt's version list, if any. */
export function versionByRev(versions: readonly Version[] | undefined, rev: string | undefined): Version | undefined {
  return rev === undefined ? undefined : versions?.find((v) => v.rev === rev)
}
