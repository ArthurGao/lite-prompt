import { screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'
import type { RepoSummary } from '@/client/types.gen'
import { renderWithRouter } from '@/test/render'
import { RepoList } from './RepoList'

// RepoList links to the repo page, so it renders inside a router
const render = (ui: ReactNode) => renderWithRouter(ui)

const repo: RepoSummary = {
  repo_id: 'abc123def4567890',
  name: 'lite-rag',
  kind: 'local',
  source: '/x/lite-rag',
  ref: 'HEAD',
  sha: 'a1b2c3d4e5f60718293a4b5c6d7e8f9012345678',
  branch: 'main',
}

describe('RepoList', () => {
  it('shows the name, branch and short sha of each repo', async () => {
    await render(<RepoList repos={[repo]} />)
    const row = screen.getByRole('listitem')
    expect(row).toHaveTextContent('lite-rag')
    expect(row).toHaveTextContent('main · a1b2c3d')
    expect(row).toHaveTextContent('/x/lite-rag')
    expect(row).not.toHaveTextContent('a1b2c3d4')
  })

  it('links each repo to its page at the listed snapshot', async () => {
    await render(<RepoList repos={[repo]} />)
    expect(screen.getByRole('link', { name: 'lite-rag' })).toHaveAttribute(
      'href',
      '/repos/abc123def4567890?at=a1b2c3d4e5f60718293a4b5c6d7e8f9012345678',
    )
  })

  it('says "detached" when the repo has no branch', async () => {
    await render(<RepoList repos={[{ ...repo, branch: null }]} />)
    expect(screen.getByRole('listitem')).toHaveTextContent('detached · a1b2c3d')
  })

  it('explains how to open a repo when none is open', async () => {
    await render(<RepoList repos={[]} />)
    expect(screen.queryByRole('listitem')).toBeNull()
    expect(screen.getByText(/No repository open/)).toHaveTextContent(
      'No repository open — run liteprompt view <path>',
    )
  })
})
