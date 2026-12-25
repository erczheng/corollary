import { useEffect } from 'react'
import { useUIStore } from '../lib/store'
import { applyTheme } from '../lib/theme'

/** Keeps the `dark` class on <html> in sync with the theme store. */
export function useThemeSync() {
  const theme = useUIStore((s) => s.theme)

  useEffect(() => {
    applyTheme(theme)
  }, [theme])
}
