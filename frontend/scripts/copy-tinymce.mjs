/**
 * Копирует самохостящуюся сборку TinyMCE из `node_modules/tinymce` в `public/tinymce`.
 *
 * Редактор заданий грузится со своего домена (`/tinymce/tinymce.min.js`), а не с
 * `cdn.tiny.cloud`: CDN в учебной сети часто недоступен, а для self-hosted
 * community-редакции не нужен API-ключ (см. `license_key: 'gpl'` в
 * `app/components/TinyRichEditor.vue`).
 *
 * Запускается из `npm run dev` / `npm run build` (см. package.json). Повторный
 * запуск ничего не делает, если версия пакета не менялась.
 */
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const projectRoot = dirname(dirname(fileURLToPath(import.meta.url)))
const packageDir = join(projectRoot, 'node_modules', 'tinymce')
const targetDir = join(projectRoot, 'public', 'tinymce')
const markerFile = join(targetDir, '.version')

/** Что именно нужно в рантайме: ядро, темы, модели, иконки, скины и плагины. */
const ENTRIES = ['tinymce.min.js', 'license.md', 'icons', 'models', 'plugins', 'skins', 'themes']

if (!existsSync(packageDir)) {
  console.error('[tinymce] пакет не установлен: выполните `npm install`')
  process.exit(1)
}

const { version } = JSON.parse(readFileSync(join(packageDir, 'package.json'), 'utf8'))
const force = process.argv.includes('--force')

if (!force && existsSync(markerFile) && readFileSync(markerFile, 'utf8').trim() === version) {
  console.log(`[tinymce] public/tinymce уже собран (v${version})`)
  process.exit(0)
}

rmSync(targetDir, { recursive: true, force: true })
mkdirSync(targetDir, { recursive: true })

for (const entry of ENTRIES) {
  cpSync(join(packageDir, entry), join(targetDir, entry), { recursive: true })
}

writeFileSync(markerFile, `${version}\n`)
console.log(`[tinymce] public/tinymce обновлён до v${version}`)
