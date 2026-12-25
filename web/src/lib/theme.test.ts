import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { applyTheme, loadTheme, saveTheme } from './theme'

const KEY = 'corollary:theme'

beforeEach(() => {
  window.localStorage.clear()
  document.documentElement.classList.remove('dark')
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('loadTheme', () => {
  it('returns the stored preference', () => {
    window.localStorage.setItem(KEY, 'dark')
    expect(loadTheme()).toBe('dark')

    window.localStorage.setItem(KEY, 'light')
    expect(loadTheme()).toBe('light')
  })

  it('falls back to light on a first run', () => {
    expect(loadTheme()).toBe('light')
  })

  it('discards a value that is not a theme', () => {
    window.localStorage.setItem(KEY, 'midnight')
    expect(loadTheme()).toBe('light')
  })

  it('survives storage that throws on read', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('SecurityError')
    })

    expect(() => loadTheme()).not.toThrow()
    expect(loadTheme()).toBe('light')
  })
})

describe('saveTheme', () => {
  it('records the preference so the next load returns it', () => {
    saveTheme('dark')
    expect(loadTheme()).toBe('dark')
  })

  it('survives storage that throws on write', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })

    expect(() => saveTheme('dark')).not.toThrow()
  })
})

describe('applyTheme', () => {
  it('puts the dark class on <html> and takes it off again', () => {
    applyTheme('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)

    applyTheme('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)
  })

  it('is idempotent', () => {
    applyTheme('dark')
    applyTheme('dark')
    expect(document.documentElement.className.match(/dark/g)).toHaveLength(1)
  })
})

describe('what is persisted', () => {
  it('writes exactly one key, and it is the theme', () => {
    saveTheme('dark')

    expect(Object.keys(window.localStorage)).toEqual([KEY])
    expect(window.localStorage.getItem(KEY)).toBe('dark')
  })
})
