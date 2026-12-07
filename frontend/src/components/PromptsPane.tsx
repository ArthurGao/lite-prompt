import { Link } from '@tanstack/react-router'
import { useState } from 'react'
import type { PromptList } from '@/client/types.gen'
import { relativeAge } from '@/lib/format'
import { Notice, PaneTitle } from './ui'

function splitPath(path: string): { dir: string; base: string } {
  const cut = path.lastIndexOf('/')
  return cut < 0 ? { dir: '', base: path } : { dir: path.slice(0, cut), base: path.slice(cut + 1) }
}

/** The prompts at the snapshot, filtered by a substring of the path. */
export function PromptsPane({
  repoId,
  list,
  selectedPath,
}: {
  repoId: string
  list: PromptList
  selectedPath: string | undefined
}) {
  const [filter, setFilter] = useState('')
  const needle = filter.trim().toLowerCase()
  const shown = needle
    ? list.prompts.filter((p) => p.path.toLowerCase().includes(needle))
    : list.prompts
  return (
    <>
      <PaneTitle>
        <span>Prompts · {list.prompts.length}</span>
      </PaneTitle>
      <label className="mx-3.5 mb-2 flex items-center gap-1.5 text-muted">
        <span className="sr-only">Filter prompts</span>
        <input
          type="search"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="filter prompts…"
          className="w-full rounded border border-rule-strong bg-raised px-2 py-1 text-ink"
        />
      </label>
      {list.config_error && (
        <Notice tone="warn" className="mx-3.5 mb-2 text-[11px]">
          Repo config ignored: {list.config_error}
        </Notice>
      )}
      {list.prompts.length === 0 ? (
        <p className="px-3.5 py-2 text-ink-2">
          No prompt files at this snapshot (config: {list.config_source}).
        </p>
      ) : shown.length === 0 ? (
        <p className="px-3.5 py-2 text-muted">No prompt matches “{filter}”.</p>
      ) : (
        <ul>
          {shown.map((prompt) => {
            const { dir, base } = splitPath(prompt.path)
            const selected = prompt.path === selectedPath
            return (
              <li key={prompt.path}>
                <Link
                  to="/repos/$repoId"
                  params={{ repoId }}
                  search={(prev) => ({ at: prev.at, path: prompt.path })}
                  title={prompt.path}
                  aria-current={selected ? 'page' : undefined}
                  className={`block px-3.5 py-1 hover:bg-hover ${
                    selected ? 'bg-select font-medium shadow-[inset_2px_0_0_var(--focus)]' : ''
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate">{base}</span>
                    {prompt.modified && (
                      <span
                        title="modified in working copy"
                        className="rounded-[3px] bg-warn-wash px-1 text-[10px] font-semibold text-warn-text"
                      >
                        M
                      </span>
                    )}
                    <span className="mono text-[11px] text-muted">{prompt.versions}v</span>
                    <span className="w-6 text-right text-[11px] text-muted">
                      {relativeAge(prompt.last_change)}
                    </span>
                  </span>
                  {(dir || prompt.latest_mark) && (
                    <span className="flex items-center gap-2 text-[11px] text-muted">
                      <span className="min-w-0 flex-1 truncate">{dir}</span>
                      {prompt.latest_mark && (
                        <span className="rounded-[3px] border border-rule-strong px-1 text-ink-2">
                          {prompt.latest_mark}
                        </span>
                      )}
                    </span>
                  )}
                </Link>
              </li>
            )
          })}
        </ul>
      )}
    </>
  )
}
