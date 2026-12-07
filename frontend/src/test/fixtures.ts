import type {
  AppInfo,
  Content,
  Diff,
  PromptList,
  PromptSummary,
  RepoDetail,
  RepoSummary,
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
    id: PATH,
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
  id: PATH,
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
  versions: [{ ...commit(OTHER_V1, 1, 'feat(route): add'), path: OTHER_PATH, id: OTHER_PATH }],
}

export function content(rev: string, text = 'You answer questions.\n{{ question }}\n'): Content {
  return {
    at: SHA_NOW,
    path: PATH,
    id: PATH,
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

/* Prompts found as strings in code (design §18). Ids are `path#symbol`, plus `@n` when one symbol
 * holds several strings; the Python one has a space and non-ASCII letters in its path. */

export const CODE_PATH = 'src/Ppm/DraftService.cs'
export const CODE_ID = `${CODE_PATH}#Ppm.DraftService.BuildPrompt.systemPrompt@2`
export const CODE_ID_2 = `${CODE_PATH}#Ppm.DraftService.Summarise.userTemplate`
export const UNCERTAIN_ID = `${CODE_PATH}#Ppm.DraftService.Labels.helpText`
export const PY_PATH = 'app/agents/réviseur agent.py'
export const PY_ID = `${PY_PATH}#réviseur.SYSTEM_PROMPT`
export const C1 = '5555555eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'
export const C2 = '6666666fffffffffffffffffffffffffffffffff'

type CodeFields = Pick<
  PromptSummary,
  'symbol' | 'line' | 'confidence' | 'detected_by' | 'reasons' | 'language'
>

function codePrompt(path: string, id: string, fields: CodeFields): PromptSummary {
  return {
    path,
    id,
    kind: 'code',
    versions: 2,
    last_change: '2026-12-04T10:00:00Z',
    latest_mark: null,
    modified: false,
    ...fields,
  }
}

export const codeSystem = codePrompt(CODE_PATH, CODE_ID, {
  language: 'csharp',
  symbol: 'Ppm.DraftService.BuildPrompt.systemPrompt',
  line: 42,
  confidence: 0.86,
  detected_by: 'static',
  reasons: ['name: systemPrompt', 'sink: SystemChatMessage', 'template: {sourceDocument}'],
})

export const codeUser = codePrompt(CODE_PATH, CODE_ID_2, {
  language: 'csharp',
  symbol: 'Ppm.DraftService.Summarise.userTemplate',
  line: 88,
  confidence: 0.912,
  detected_by: 'config',
  reasons: ['config: confirm'],
})

export const codeUncertain = codePrompt(CODE_PATH, UNCERTAIN_ID, {
  language: 'csharp',
  symbol: 'Ppm.DraftService.Labels.helpText',
  line: 120,
  confidence: 0.52,
  detected_by: 'uncertain',
  reasons: ['shape: several lines'],
})

export const codePython = codePrompt(PY_PATH, PY_ID, {
  language: 'python',
  symbol: 'réviseur.SYSTEM_PROMPT',
  line: 7,
  confidence: 0.97,
  detected_by: 'static',
  reasons: ['name: SYSTEM_PROMPT'],
})

/* The model review (design §18.3): one candidate a model confirmed, one still waiting for it. */
export const MODEL_ID = `${CODE_PATH}#Ppm.DraftService.Review.reviewPrompt`
export const PENDING_ID = `${CODE_PATH}#Ppm.DraftService.Notes.notePrompt`

export const codeModel = codePrompt(CODE_PATH, MODEL_ID, {
  language: 'csharp',
  symbol: 'Ppm.DraftService.Review.reviewPrompt',
  line: 150,
  confidence: 0.5,
  detected_by: 'model',
  reasons: ['name: reviewPrompt', 'model: user — Asks a model to review a draft.'],
})

export const codePending = codePrompt(CODE_PATH, PENDING_ID, {
  language: 'csharp',
  symbol: 'Ppm.DraftService.Notes.notePrompt',
  line: 160,
  confidence: 0.5,
  detected_by: 'uncertain',
  reasons: ['name: notePrompt', 'model: review pending'],
})

/** A prompt file, a static code prompt, a model-confirmed one and one pending review. */
export const reviewedPrompts: PromptList = {
  ...prompts,
  prompts: [...prompts.prompts.slice(0, 1), codeSystem, codeModel, codePending],
}

/** Two prompt files and four code prompts (one uncertain) in two source files. */
export const mixedPrompts: PromptList = {
  ...prompts,
  prompts: [...prompts.prompts, codeSystem, codeUser, codeUncertain, codePython],
}

export function codeVersions(id: string, path = CODE_PATH): VersionList {
  return {
    at: SHA_NOW,
    path,
    id,
    history_start: 'added',
    versions: [
      commit(C2, 2, 'fix(draft): one citation', { path, id }),
      commit(C1, 1, 'feat(draft): system prompt', { path, id }),
    ],
  }
}

export function codeContent(rev: string): Content {
  return {
    at: SHA_NOW,
    path: CODE_PATH,
    id: CODE_ID,
    rev,
    blob: 'blob-cs',
    text: 'You draft replies for {sourceDocument}.\nCite {expr} once.\n',
    tokens: { estimate: 18, encoding: 'o200k_base' },
    variables: null,
    code_context: {
      first_line: 40,
      lines: [
        '    public string BuildPrompt(Doc doc)',
        '    {',
        '        var systemPrompt = $"You draft replies for {doc.Source}." +',
        '            $"Cite {Pick(doc)} once.";',
        '        return systemPrompt;',
        '    }',
      ],
      string_first: 42,
      string_last: 43,
    },
  }
}

/* The home page (design §19): what the viewer offers, and repos a visitor opened. */

export const localInfo: AppInfo = {
  mode: 'local',
  can_open: true,
  open_kinds: ['github', 'local'],
  limits: null,
  assist: null,
}

export const servedInfo: AppInfo = {
  mode: 'served',
  can_open: true,
  open_kinds: ['github'],
  limits: { clone_timeout_s: 120, max_clone_mb: 300, max_repos: 20, opens_per_ip_per_hour: 10 },
  assist: null,
}

/** A viewer with the assistant: served mode asks for a code, local mode does not. */
export function assistInfo(needsCode: boolean): AppInfo {
  return {
    ...(needsCode ? servedInfo : localInfo),
    assist: { needs_code: needsCode, limits: { calls_per_code_per_day: 30, calls_per_day: 100 } },
  }
}

export const closedInfo: AppInfo = {
  mode: 'served',
  can_open: false,
  open_kinds: ['github'],
  limits: null,
  assist: null,
}

export const VISITOR_ID = 'feedc0ffee123456'
export const VISITOR_SHA = '7777777aaaabbbbccccddddeeeeffff000011112'

export const visitorRepo: RepoDetail = {
  repo_id: VISITOR_ID,
  name: 'support-bot',
  kind: 'github',
  source: 'example-org/support-bot',
  ref: 'main',
  sha: VISITOR_SHA,
  branch: 'main',
  pinned: false,
}

export const otherVisitorRepo: RepoSummary = {
  ...visitorRepo,
  repo_id: '0123456789abcdef',
  name: 'triage-flows',
  source: 'sample-team/triage-flows',
  sha: '8888888aaaabbbbccccddddeeeeffff000011112',
}
