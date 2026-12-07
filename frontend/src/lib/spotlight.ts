import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { Version } from '@/client/types.gen'

/*
 * Highlights on the repo page: the guide's "Show me" links put `hl=<spot>` in the URL and the
 * named control is outlined in the accent colour, pulsing three times (`hl-pulse`, styles.css),
 * then calm (`hl`) until the visitor clicks or presses a key. The first-visit hint flashes the
 * L / R buttons the same way, pulses only. With reduced motion nothing pulses.
 */

export const SPOTS = ['prompts', 'code', 'versions', 'lr', 'compare', 'uncertain', 'edit', 'newdraft', 'assist'] as const
export type Spot = (typeof SPOTS)[number]

/** Reads `hl` from the URL; anything else is no highlight. */
export function spotParam(value: unknown): Spot | undefined {
  return SPOTS.find((spot) => spot === value)
}

/** Where a spot leads once dismissed: after the L / R buttons, the compare link they enable. */
const NEXT: Partial<Record<Spot, Spot>> = { lr: 'compare' }

export function prefersReducedMotion(): boolean {
  try {
    return globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  } catch {
    return false
  }
}

/**
 * The spot outlined now: the requested one until the first click or key press anywhere, then the
 * one it leads to, if any. A new request (the URL's `hl` changes) starts over. The outlined
 * control is scrolled into view once, when it first appears (the panes fill in as data loads).
 */
export function useSpotlight(requested: Spot | undefined): Spot | undefined {
  const [state, setState] = useState({ requested, spot: requested })
  if (state.requested !== requested) setState({ requested, spot: requested })
  const spot = state.requested === requested ? state.spot : requested
  useEffect(() => {
    if (!spot) return
    const dismiss = () => setState((s) => ({ ...s, spot: s.spot && NEXT[s.spot] }))
    window.addEventListener('click', dismiss, true)
    window.addEventListener('keydown', dismiss, true)
    return () => {
      window.removeEventListener('click', dismiss, true)
      window.removeEventListener('keydown', dismiss, true)
    }
  }, [spot])
  const scrolledTo = useRef<Spot | undefined>(undefined)
  // after every render: the control may only now be in the page
  useEffect(() => {
    if (!spot) scrolledTo.current = undefined
    if (!spot || scrolledTo.current === spot) return
    const el = document.querySelector('.hl')
    if (!el) return
    scrolledTo.current = spot
    el.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  })
  return spot
}

/** The two newest versions a compare can use: R on the newest, L on the one before. */
export function suggestedPicks(versions: Version[]): { left?: string; right?: string } {
  const [right, left] = versions.filter((v) => v.kind !== 'deleted')
  return { left: left?.rev, right: right?.rev }
}

type Spotlight = {
  /** The spot outlined (pulsing, then calm). */
  spot?: Spot
  /** A spot that only pulses (the first-visit hint). */
  flash?: Spot
  motion: boolean
}

export const SpotlightContext = createContext<Spotlight>({ motion: false })

/** The highlight classes for an element that may be the spot (`when` narrows it to one row). */
export function spotClass(name: Spot, { spot, flash, motion }: Spotlight, when = true): string {
  if (!when) return ''
  if (spot === name) return motion ? 'hl hl-pulse' : 'hl'
  if (flash === name && motion) return 'hl-pulse'
  return ''
}

/** `spotClass` for a control below the repo page's `SpotlightContext`. */
export function useSpot(name: Spot, when = true): string {
  return spotClass(name, useContext(SpotlightContext), when)
}
