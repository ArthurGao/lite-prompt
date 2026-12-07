import type { DiffSummary, TokenCount, Version } from '@/client/types.gen'

/** The short form of a commit sha shown everywhere in the viewer. */
export function shortSha(sha: string): string {
  return sha.slice(0, 7)
}

const MINUTE = 60_000
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

/** A compact age for list columns: "now", "5m", "3h", "2d", "3w", "4mo", "2y". */
export function relativeAge(iso: string | null, now: number = Date.now()): string {
  if (!iso) return ''
  const then = Date.parse(iso)
  if (Number.isNaN(then)) return ''
  const ago = Math.max(0, now - then)
  if (ago < MINUTE) return 'now'
  if (ago < HOUR) return `${Math.floor(ago / MINUTE)}m`
  if (ago < DAY) return `${Math.floor(ago / HOUR)}h`
  if (ago < 14 * DAY) return `${Math.floor(ago / DAY)}d`
  if (ago < 60 * DAY) return `${Math.floor(ago / (7 * DAY))}w`
  if (ago < 365 * DAY) return `${Math.floor(ago / (30 * DAY))}mo`
  return `${Math.floor(ago / (365 * DAY))}y`
}

/** "v12" for a commit version, "WT" for the working copy. */
export function versionLabel(version: Pick<Version, 'kind' | 'number'>): string {
  if (version.kind !== 'commit') return 'WT'
  return version.number === null ? 'v?' : `v${version.number}`
}

/** The sha column of a version row: the short sha, or what the pseudo-version stands for. */
export function versionSha(version: Pick<Version, 'kind' | 'rev'>): string {
  if (version.kind === 'worktree') return 'working'
  if (version.kind === 'deleted') return 'deleted'
  return shortSha(version.rev)
}

/** The encoding's short name in the estimate label ("o200k_base" → "o200k"). */
export function encodingLabel(tokens: Pick<TokenCount, 'encoding'>): string {
  return (tokens.encoding ?? 'o200k_base').replace(/_base$/, '')
}

/** A count in groups of three split by spaces, as the draft cap is written: 100001 → "100 001". */
export function spacedCount(n: number): string {
  return String(n).replace(/\B(?=(\d{3})+$)/g, ' ')
}

/** A token estimate as shown, never rounded: "412", "1,204", or "—" when there is no count. */
export function tokenNumber(tokens: TokenCount | null): string {
  if (!tokens || tokens.estimate === null) return '—'
  return tokens.estimate.toLocaleString('en-US')
}

/** Why a count is missing, for the "—" tooltip. */
export function tokenReason(tokens: TokenCount | null): string {
  return tokens?.reason || 'no token count available'
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** "2 minutes", "1 minute"; seconds when not whole minutes ("90 seconds"). */
export function duration(seconds: number): string {
  const m = seconds / 60
  return Number.isInteger(m) ? plural(m, 'minute') : plural(seconds, 'second')
}

/** "2 min"; "90 s" when not whole minutes. */
export function shortDuration(seconds: number): string {
  const m = seconds / 60
  return Number.isInteger(m) ? `${m} min` : `${seconds} s`
}

/** "+1 line · −2 lines · 4 changed", zero parts left out; "no line changes" when all are zero. */
export function linesSummary(summary: DiffSummary): string {
  const parts: string[] = []
  if (summary.lines_added) parts.push(`+${plural(summary.lines_added, 'line')}`)
  if (summary.lines_removed) parts.push(`−${plural(summary.lines_removed, 'line')}`)
  if (summary.lines_changed) parts.push(`${summary.lines_changed} changed`)
  return parts.length ? parts.join(' · ') : 'no line changes'
}

/** "+14 −4 words". */
export function wordsSummary(summary: DiffSummary): string {
  return `+${summary.words_added} −${summary.words_removed} words`
}
