import type {
  Content,
  Diff,
  PromptList,
  RepoDetail,
  Version,
  VersionList,
} from '@/client/types.gen'

/* Made-up repo, prompts and authors (AGENTS.md rule 9), typed by the generated client. */

export const REPO_ID = 'abc123def4567890'
export const SHA_NOW = 'a1b2c3d4e5f60718293a4b5c6d7e8f9012345678'
export const SHA_OLD = '9f8e7d6c5b4a39281706f5e4d3c2b1a098765432'
export const V1 = '1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
export const V2 = '2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
export const V3 = '3333333ccccccccccccccccccccccccccccccccc'
export const PATH = 'prompts/answer_system.j2'
export const OTHER_PATH = 'prompts/route_user.j2'
export const OTHER_V1 = '4444444ddddddddddddddddddddddddddddddddd'

export const repo: RepoDetail = {
  repo_id: REPO_ID,
  name: 'demo-rag',
  kind: 'local',
  source: '/x/demo-rag',
  ref: 'HEAD',
  sha: SHA_NOW,
  branch: 'main',
}

export const prompts: PromptList = {
  at: SHA_NOW,
  config_error: null,
  config_source: 'default',
  prompts: [
    {
      path: PATH,
      id: PATH,
      versions: 3,
      last_change: '2026-12-05T10:00:00Z',
      latest_mark: 'v0.8.0',
      modified: true,
    },
    {
      path: OTHER_PATH,
      id: OTHER_PATH,
      versions: 1,
      last_change: '2026-11-01T10:00:00Z',
      latest_mark: null,
      modified: false,
    },
  ],
}

function commit(rev: string, number: number, subject: string, extra: Partial<Version> = {}): Version {
  return {
    rev,
    number,
    kind: 'commit',
    path: PATH,
    author: 'Ada Example',
    date: '2026-12-01T10:00:00Z',
    subject,
    is_merge: false,
    blob: `blob${number}`,
    marks: [],
    tokens: { estimate: 400 + number, encoding: 'o200k_base' },
    ...extra,
  }
}

export const worktree: Version = {
  rev: 'WORKTREE',
  number: null,
  kind: 'worktree',
  path: PATH,
  author: null,
  date: null,
  subject: null,
  is_merge: false,
  blob: null,
  marks: [],
  tokens: { estimate: 450, encoding: 'o200k_base' },
}

export const versions: VersionList = {
  at: SHA_NOW,
  path: PATH,
  id: PATH,
  history_start: 'added',
  versions: [
    worktree,
    commit(V3, 3, 'feat(answer): cite once', { marks: [{ tag: 'v0.9.0', differs: true }] }),
    commit(V2, 2, 'fix(answer): terse tone', { marks: [{ tag: 'v0.8.0', differs: false }] }),
    commit(V1, 1, 'feat(answer): first prompt'),
  ],
}

export const otherVersions: VersionList = {
  at: SHA_NOW,
  path: OTHER_PATH,
  id: OTHER_PATH,
  history_start: 'root',
  versions: [{ ...commit(OTHER_V1, 1, 'feat(route): add'), path: OTHER_PATH }],
}

export function content(rev: string, text = 'You answer questions.\n{{ question }}\n'): Content {
  return {
    at: SHA_NOW,
    path: PATH,
    rev,
    blob: 'blob',
    text,
    tokens: { estimate: 412, encoding: 'o200k_base' },
    variables: {
      variables: ['question'],
      attributes: [],
      references: [],
      filters: [],
      dynamic_references: 0,
      parse_error: null,
    },
  }
}

/** A diff with one replace block (word spans), an insertion and a whitespace-only change. */
export const diff: Diff = {
  at: SHA_NOW,
  left: { path: PATH, rev: V2 },
  right: { path: PATH, rev: V3 },
  coarse: false,
  inline_skipped: false,
  newline_style_changed: false,
  summary: { lines_added: 1, lines_removed: 0, lines_changed: 2, words_added: 14, words_removed: 4 },
  tokens: {
    left: { estimate: 412, encoding: 'o200k_base' },
    right: { estimate: 443, encoding: 'o200k_base' },
  },
  variables: {
    variables: { added: [], removed: [], unchanged: ['hits'] },
    attributes: { added: ['hits[].title'], removed: [], unchanged: [] },
    references: { added: [], removed: [], unchanged: [] },
    filters: { added: [], removed: [], unchanged: ['material'] },
    left_error: null,
    right_error: null,
  },
  hunks: [
    {
      left_start: 1,
      left_len: 3,
      right_start: 1,
      right_len: 4,
      lines: [
        { kind: 'equal', left_no: 1, right_no: 1, text: 'You answer questions.', spans: null, whitespace_only: false },
        {
          kind: 'delete',
          left_no: 2,
          right_no: null,
          text: 'Cite every claim.',
          spans: [
            { start: 0, end: 16, kind: 'equal' },
            { start: 16, end: 17, kind: 'delete' },
          ],
          whitespace_only: false,
        },
        {
          kind: 'delete',
          left_no: 3,
          right_no: null,
          text: '\tBe terse.  ',
          spans: null,
          whitespace_only: true,
        },
        {
          kind: 'insert',
          left_no: null,
          right_no: 2,
          text: 'Cite every claim; once.',
          spans: [
            { start: 0, end: 16, kind: 'equal' },
            { start: 16, end: 23, kind: 'insert' },
          ],
          whitespace_only: false,
        },
        {
          kind: 'insert',
          left_no: null,
          right_no: 3,
          text: 'Be terse.',
          spans: null,
          whitespace_only: true,
        },
        {
          kind: 'insert',
          left_no: null,
          right_no: 4,
          // the astral emoji is one code point but two UTF-16 units
          text: '😀 tone: kind',
          spans: [
            { start: 0, end: 8, kind: 'equal' },
            { start: 8, end: 12, kind: 'insert' },
          ],
          whitespace_only: false,
        },
      ],
    },
    {
      left_start: 10,
      left_len: 1,
      right_start: 11,
      right_len: 1,
      lines: [
        { kind: 'equal', left_no: 10, right_no: 11, text: '{% endfor %}', spans: null, whitespace_only: false },
      ],
    },
  ],
}
