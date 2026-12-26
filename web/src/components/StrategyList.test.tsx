import { beforeEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { StrategyList } from './StrategyList'
import { useUIStore } from '../lib/store'

const initialState = useUIStore.getState()

beforeEach(() => {
  useUIStore.setState(initialState, true)
})

describe('the strategy count', () => {
  it('says one is active only while one is', () => {
    const { unmount } = render(<StrategyList />)
    expect(screen.getByText(/total · one active$/)).toBeInTheDocument()
    unmount()

    useUIStore.setState({
      strategies: initialState.strategies.filter((s) => s.status !== 'active'),
    })
    render(<StrategyList />)
    expect(screen.getByText(/total · none active$/)).toBeInTheDocument()
  })
})
