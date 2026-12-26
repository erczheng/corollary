import type { ReactNode } from 'react'

export type ChipVariant = 'bullish' | 'bearish' | 'neutral' | 'caution' | 'accent'

const VARIANT_CLASSES: Record<ChipVariant, string> = {
  bullish: 'bg-bullish-container text-on-bullish-container',
  bearish: 'bg-bearish-container text-on-bearish-container',
  neutral: 'bg-neutral-container text-on-neutral-container',
  caution: 'bg-caution-container text-on-caution-container',
  accent: 'bg-accent-container text-on-accent-container',
}

export function Chip({
  variant,
  title,
  children,
}: {
  variant: ChipVariant
  /** Hover text. A chip is often an abbreviation of something longer — the
   * full meaning has to be reachable without leaving the row. */
  title?: string
  children: ReactNode
}) {
  return (
    <span
      title={title}
      className={`inline-flex h-6 items-center rounded-full px-2 text-label-sm ${VARIANT_CLASSES[variant]}`}
    >
      {children}
    </span>
  )
}
