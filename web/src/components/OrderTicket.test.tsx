import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { OrderTicket } from './OrderTicket'
import { ACCOUNT_SNAPSHOTS } from '../lib/mockData'
import { queryClient } from '../lib/queryClient'
import { useUIStore } from '../lib/store'
import type { Position } from '../lib/types'

const initialState = useUIStore.getState()
const HELD: Position = { ...ACCOUNT_SNAPSHOTS.paper.positions[0], quantity: 3 }

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => {})))
})

afterEach(() => {
  useUIStore.setState(initialState, true)
  queryClient.clear()
  vi.unstubAllGlobals()
})

/** The ticket as it is once orders can be placed. */
function ticket(position: Position) {
  return (
    <QueryClientProvider client={queryClient}>
      <OrderTicket
        position={position}
        mode="close"
        onModeChange={() => {}}
        equity={100_000}
        equityPending={false}
        strategyName={null}
      />
    </QueryClientProvider>
  )
}

it('sends nothing when the position shrinks below the order being confirmed', () => {
  const submitPositionOrder = vi.fn()
  useUIStore.setState({ submitPositionOrder })
  const { rerender } = render(ticket(HELD))
  fireEvent.click(screen.getByRole('button', { name: 'Review close' }))

  rerender(ticket({ ...HELD, quantity: 1 }))
  const confirm = screen.getByRole('button', { name: 'Close position' })
  fireEvent.click(confirm)
  expect(submitPositionOrder).not.toHaveBeenCalled()
  const dialog = screen.getByRole('alertdialog')
  expect(within(dialog).getByText(/You hold 1 contract/)).toBeInTheDocument()

  rerender(ticket(HELD))
  fireEvent.click(confirm)
  expect(submitPositionOrder).toHaveBeenCalledTimes(1)
})
