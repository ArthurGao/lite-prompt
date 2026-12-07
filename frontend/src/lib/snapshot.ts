import { createContext, useContext } from 'react'
import type { RepoDetail } from '@/client/types.gen'

/**
 * The repo and the snapshot (`at`) the page reads. The layout route provides it once the URL names a
 * snapshot, so every history request below it uses the same `at` (design §5).
 */
export type Snapshot = { repo: RepoDetail; at: string }

export const SnapshotContext = createContext<Snapshot | null>(null)

export function useSnapshot(): Snapshot {
  const snapshot = useContext(SnapshotContext)
  if (!snapshot) throw new Error('useSnapshot() is used outside the repo layout route')
  return snapshot
}
