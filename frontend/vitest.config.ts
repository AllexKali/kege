import { fileURLToPath } from 'node:url'

import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vitest/config'

/**
 * Vitest для фронтенда (ТЗ: тесты бэка и фронта).
 *
 * Покрываем чистую логику виджетов Части 1 (`app/utils/answerWidgets.ts`),
 * проверку файла обмена (`app/utils/variantDocument.ts`) и сами компоненты
 * виджетов. Nuxt-рантайм не поднимаем: модули используют явные импорты.
 */
export default defineConfig({
  plugins: [vue()],
  // Nuxt-константы окружения: тесты выполняются в «клиентском» окружении
  // (happy-dom), поэтому `import.meta.client` — истина.
  define: {
    'import.meta.client': 'true',
    'import.meta.server': 'false'
  },
  test: {
    environment: 'happy-dom',
    include: ['tests/**/*.spec.ts'],
    globals: true
  },
  resolve: {
    alias: {
      '~': fileURLToPath(new URL('./app', import.meta.url)),
      '@': fileURLToPath(new URL('./app', import.meta.url))
    }
  }
})
