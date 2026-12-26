import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { RefreshButton } from './RefreshButton'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('RefreshButton, on a page open for a while', () => {
  it('stays usable after a click when nothing throttles it', () => {
    render(<RefreshButton onRefresh={() => {}} label="Refresh the ledger" cooldownMs={0} />)
    act(() => vi.advanceTimersByTime(5 * 60_000))

    fireEvent.click(screen.getByRole('button'))

    expect(screen.getByRole('button', { name: 'Refresh the ledger' })).toBeEnabled()
  })

  it('counts the cooldown from the click', () => {
    render(<RefreshButton onRefresh={() => {}} />)
    act(() => vi.advanceTimersByTime(5 * 60_000))

    fireEvent.click(screen.getByRole('button'))
    expect(screen.getByRole('button', { name: /available in 60s/ })).toBeDisabled()

    act(() => vi.advanceTimersByTime(60_000))
    expect(screen.getByRole('button', { name: 'Refresh recommendations' })).toBeEnabled()
  })
})
