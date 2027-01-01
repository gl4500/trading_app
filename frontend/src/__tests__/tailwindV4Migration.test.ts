// Tailwind 4 migration guards (TA-housekeeping-20270101, Dependabot #107 / finding X-41).
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import config from '../../tailwind.config.js'
import v3Palette from '../../tailwind.v3-palette.js'

const root = resolve(__dirname, '../..')
const read = (p: string) => readFileSync(resolve(root, p), 'utf8')

describe('Tailwind 4 migration', () => {
  it('keeps the Tailwind 3 colour palette (v4 redefines it in oklch)', () => {
    const colors = (config as any).theme.extend.colors
    expect(colors.green[400]).toBe('#4ade80')
    expect(colors.red[400]).toBe('#f87171')
    expect(colors.blue[600]).toBe('#2563eb')
    expect(colors.gray[200]).toBe('#e5e7eb')
    expect(Object.keys(v3Palette)).toHaveLength(22)
  })

  it('keeps the custom gray shades', () => {
    const gray = (config as any).theme.extend.colors.gray
    expect([gray[850], gray[900], gray[950]]).toEqual(['#1a1f2e', '#0f1117', '#080b11'])
  })

  it('uses the v4 entry point and PostCSS plugin, not v3 directives', () => {
    const css = read('src/index.css')
    expect(css).toContain('@import "tailwindcss";')
    expect(css).toContain('@config "../tailwind.config.js";')
    expect(css).not.toMatch(/@tailwind\s+(base|components|utilities)/)
    expect(read('postcss.config.js')).toContain('"@tailwindcss/postcss"')
  })

  it('has no Tailwind 3-only utilities left in components', () => {
    const files = ['LoginPage', 'SentinelPanel', 'SignalsPanel', 'TradeLog', 'PortfolioChart']
      .map(n => read(`src/components/${n}.tsx`)).join('\n')
    expect(files).not.toMatch(/(?<![\w-])outline-none(?![\w-])/)
    expect(files).not.toMatch(/\b(bg|border|text)-opacity-\d+/)
  })
})
