/**
 * Копирует KaTeX (стили и шрифты) из `node_modules/katex/dist` в `public/katex`.
 *
 * Нужно для формул внутри iframe редактора TinyMCE: у iframe своя голова
 * документа, глобальные стили приложения туда не попадают. TinyMCE получает
 * CSS по стабильному адресу `/katex/katex.min.css` (см. `TinyRichEditor.vue`),
 * а шрифты лежат рядом в `/katex/fonts` — ровно так, как их ждёт CSS KaTeX.
 *
 * На страницах вывода KaTeX по-прежнему подключается из npm через Nuxt,
 * поэтому здесь копируется только то, что нужно редактору.
 *
 * Запускается из `npm run dev` / `npm run build` (см. package.json). Повторный
 * запуск ничего не делает, если версия пакета не менялась.
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = dirname(dirname(fileURLToPath(import.meta.url)))
const packageDir = join(projectRoot, 'node_modules', 'katex')
const distDir = join(packageDir, 'dist')
const targetDir = join(projectRoot, 'public', 'katex')
const markerFile = join(targetDir, '.version')

const ENTRIES = ['katex.min.css', 'fonts']

if (!existsSync(distDir)) {
  console.error('[katex] пакет не установлен: выполните `npm install`')
  process.exit(1)
}

const { version } = JSON.parse(readFileSync(join(packageDir, 'package.json'), 'utf8'))
const force = process.argv.includes('--force')

if (!force && existsSync(markerFile) && readFileSync(markerFile, 'utf8').trim() === version) {
  console.log(`[katex] public/katex уже собран (v${version})`)
  process.exit(0)
}

rmSync(targetDir, { recursive: true, force: true })
mkdirSync(targetDir, { recursive: true })

for (const entry of ENTRIES) {
  cpSync(join(distDir, entry), join(targetDir, entry), { recursive: true })
}

writeFileSync(markerFile, `${version}\n`)
console.log(`[katex] public/katex обновлён до v${version}`)
