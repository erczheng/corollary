import { describe, expect, it } from 'vitest'
import { compile } from 'tailwindcss'
import theme from 'tailwindcss/theme.css?raw'
import source from './index.css?raw'

/** The stylesheet without its imports, on Tailwind's own theme. */
async function build(candidates: string[]): Promise<string> {
  const own = source.replace(/^@import .*$/gm, '')
  const { build } = await compile(`${theme}\n@tailwind utilities;\n${own}`)
  return build(candidates)
}

describe('the design tokens', () => {
  it('gives the plain rounded class the 0.5rem of buttons and inputs', async () => {
    const css = await build(['rounded'])
    expect(css).toMatch(/\.rounded \{\s*border-radius: var\(--radius\);/)
    expect(css).toMatch(/--radius: 0\.5rem;/)
  })

  it('draws native controls in the theme the app is showing', async () => {
    const css = await build([])
    expect(css).toMatch(/:root \{[^}]*color-scheme: light;/)
    expect(css).toMatch(/\.dark \{[^}]*color-scheme: dark;/)
    expect(css).not.toMatch(/color-scheme: light dark/)
  })
})
