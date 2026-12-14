import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

describe('публичный отчёт', () => {
  it('помечен public и не блокируется глобальным auth guard', () => {
    const source = readFileSync(resolve(process.cwd(), 'app/pages/report/[token].vue'), 'utf8')
    expect(source).toMatch(/definePageMeta\(\{[\s\S]*public:\s*true/)
  })
})
