import { useState } from 'react'
import { describe, it, expect } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { SymbolCombobox } from './SymbolCombobox'

function Picker() {
  const [value, setValue] = useState<string | null>(null)
  return (
    <SymbolCombobox symbols={['AAPL', 'SPY']} value={value} onChange={setValue} label="Symbol" />
  )
}

function openedBox(): HTMLElement {
  render(<Picker />)
  const box = screen.getByRole('combobox', { name: 'Symbol' })
  act(() => box.focus())
  expect(screen.getByRole('listbox')).toBeInTheDocument()
  return box
}

describe('SymbolCombobox', () => {
  it('opens again on a click after a choice, which leaves the box focused', () => {
    const box = openedBox()
    fireEvent.mouseDown(screen.getByRole('option', { name: 'AAPL' }))
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    expect(box).toHaveFocus()

    fireEvent.click(box)
    expect(screen.getByRole('listbox')).toBeInTheDocument()
  })

  it('closes when Tab moves on', () => {
    const box = openedBox()
    fireEvent.keyDown(box, { key: 'Tab' })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })
})
