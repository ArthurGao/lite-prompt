/** The short form of a commit sha shown everywhere in the viewer. */
export function shortSha(sha: string): string {
  return sha.slice(0, 7)
}
