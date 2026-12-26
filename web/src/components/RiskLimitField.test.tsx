import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { RiskLimitField } from './RiskLimitField'
import type { RiskLimit, RiskLimitKey } from '../lib/types'

function limit(key: RiskLimitKey, value: number | null): RiskLimit {
  return { key, label: 'Some limit', value, unit: '%', min: 1, max: 100, help: 'Help.' }
}

function raise(key: RiskLimitKey, equity: number | null): string {
  render(<RiskLimitField limit={limit(key, 20)} equity={equity} onCommit={() => {}} />)
  fireEvent.change(screen.getByLabelText('Some limit'), { target: { value: '25' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  return screen.getByRole('alertdialog').textContent ?? ''
}

describe('The raise confirm says what the limit governs', () => {
  it.each([
    ['max_risk_per_trade_pct', 'the ceiling on one position'],
    ['max_daily_loss_pct', 'the session loss that halts the engine'],
    ['max_exposure_per_underlying', 'the ceiling on exposure to one underlying'],
    ['max_net_directional_pct', 'the ceiling on net directional exposure'],
  ] as const)('%s', (key, governs) => {
    expect(raise(key, 100_000)).toContain(`takes ${governs} from $20,000.00 to $25,000.00`)
  })

  it('without a balance too', () => {
    const text = raise('max_daily_loss_pct', null)
    expect(text).toContain('raises the session loss that halts the engine')
    expect(text).not.toMatch(/one position/)
  })
})

describe('A limit with no ceiling configured', () => {
  it('reports no error before anything is typed', () => {
    render(
      <RiskLimitField limit={limit('max_daily_loss_pct', null)} equity={null} onCommit={() => {}} />,
    )

    expect(screen.getByText(/No ceiling is currently configured/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Some limit')).toHaveAttribute('aria-invalid', 'false')
  })
})

it('still reports a configured limit that was cleared', () => {
  render(
    <RiskLimitField limit={limit('max_daily_loss_pct', 20)} equity={null} onCommit={() => {}} />,
  )
  fireEvent.change(screen.getByLabelText('Some limit'), { target: { value: '' } })

  expect(screen.getByRole('alert')).toHaveTextContent('Enter a number.')
})
