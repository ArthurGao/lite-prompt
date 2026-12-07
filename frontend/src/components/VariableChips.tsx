import type { CategoryDiff, ParseError, VariableDiff, Variables } from '@/client/types.gen'

const VARS_TOOLTIP =
  'Names the template reads from its caller. A global the host registers also appears here.'

function chip(kind: 'plain' | 'added' | 'removed') {
  const base = 'mono rounded-[3px] px-1.5'
  if (kind === 'added') return `${base} bg-ins-line text-ins-text`
  if (kind === 'removed') return `${base} bg-del-line text-del-text`
  return `${base} bg-canvas text-ink-2`
}

export function parseErrorText(error: ParseError): string {
  return error.line === null ? error.message : `line ${error.line}: ${error.message}`
}

/** What one version's template asks of its caller (design §10). */
export function VariableChips({ variables }: { variables: Variables | null }) {
  if (!variables) return null
  if (variables.parse_error) {
    return (
      <span className="text-warn-text">
        template does not parse ({parseErrorText(variables.parse_error)})
      </span>
    )
  }
  const names = [...variables.variables, ...variables.attributes]
  const groups: { label: string; items: string[]; title?: string }[] = [
    { label: 'vars', items: names, title: VARS_TOOLTIP },
    { label: 'refs', items: variables.references },
    { label: 'filters', items: variables.filters.map((f) => `| ${f}`) },
  ]
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1" aria-label="Template variables">
      {groups
        .filter((g) => g.items.length > 0)
        .map((g) => (
          <span key={g.label} className="flex flex-wrap items-center gap-1" title={g.title}>
            <span className="text-muted">{g.label}</span>
            {g.items.map((item) => (
              <span key={item} className={chip('plain')}>
                {item}
              </span>
            ))}
          </span>
        ))}
      {variables.dynamic_references > 0 && (
        <span className="text-warn-text">
          {variables.dynamic_references} dynamic include
          {variables.dynamic_references === 1 ? '' : 's'}
        </span>
      )}
    </span>
  )
}

function Changes({ diff }: { diff: CategoryDiff }) {
  return (
    <>
      {diff.added.map((name) => (
        <span key={`+${name}`} className={chip('added')}>
          + {name}
        </span>
      ))}
      {diff.removed.map((name) => (
        <span key={`-${name}`} className={chip('removed')}>
          − {name}
        </span>
      ))}
    </>
  )
}

function changed(diff: CategoryDiff): boolean {
  return diff.added.length > 0 || diff.removed.length > 0
}

/** The variable changes of a diff: "vars + hits[].title − tone", per category; nothing when equal. */
export function VariableDiffChips({ diff }: { diff: VariableDiff }) {
  const names: CategoryDiff = {
    added: [...diff.variables.added, ...diff.attributes.added],
    removed: [...diff.variables.removed, ...diff.attributes.removed],
    unchanged: [],
  }
  const groups = [
    { label: 'vars', diff: names, title: VARS_TOOLTIP },
    { label: 'refs', diff: diff.references, title: undefined },
    { label: 'filters', diff: diff.filters, title: undefined },
  ].filter((g) => changed(g.diff))
  if (groups.length === 0) return <span className="text-muted">vars unchanged</span>
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1" aria-label="Variable changes">
      {groups.map((g) => (
        <span key={g.label} className="flex flex-wrap items-center gap-1" title={g.title}>
          <span>{g.label}</span>
          <Changes diff={g.diff} />
        </span>
      ))}
    </span>
  )
}
