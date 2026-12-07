import type { TokenCount, TokenDelta } from '@/client/types.gen'
import { encodingLabel, tokenNumber, tokenReason } from '@/lib/format'

function Count({ tokens }: { tokens: TokenCount | null }) {
  if (hasCount(tokens)) return <>{tokenNumber(tokens)}</>
  const reason = tokenReason(tokens)
  return (
    <span title={reason} aria-label={`no estimate: ${reason}`} className="cursor-help">
      —
    </span>
  )
}

function hasCount(tokens: TokenCount | null): tokens is TokenCount {
  return tokens !== null && tokens.estimate !== null
}

/**
 * One version's estimate, always labelled as such (design §11): "≈ 412 tokens (o200k)", or
 * "— tokens" with the backend's reason as the tooltip — never 0.
 */
export function TokenEstimate({ tokens }: { tokens: TokenCount | null }) {
  if (!hasCount(tokens)) {
    return (
      <span data-testid="tokens">
        <Count tokens={tokens} /> tokens
      </span>
    )
  }
  return (
    <span data-testid="tokens">
      ≈ <Count tokens={tokens} /> tokens{' '}
      <span className="text-muted">({encodingLabel(tokens)})</span>
    </span>
  )
}

/** The diff header's delta: "≈ 412 → 443 tokens (o200k)"; a missing side shows "—" with its reason. */
export function TokenDeltaText({ delta }: { delta: TokenDelta }) {
  const counted = hasCount(delta.left) ? delta.left : hasCount(delta.right) ? delta.right : null
  if (!counted) {
    return (
      <span data-testid="tokens">
        <Count tokens={delta.left} /> → <Count tokens={delta.right} /> tokens
      </span>
    )
  }
  return (
    <span data-testid="tokens">
      ≈ <Count tokens={delta.left} /> → <Count tokens={delta.right} /> tokens{' '}
      <span className="text-muted">({encodingLabel(counted)})</span>
    </span>
  )
}
