// https://nuxt.com/docs/api/configuration/nuxt-config
export default defineNuxtConfig({
  modules: ['@nuxt/eslint', '@nuxt/ui'],

  // SPA-режим: весь рендер на клиенте, авторизация по Bearer-токену
  ssr: false,

  devtools: {
    enabled: false
  },

  app: {
    head: {
      htmlAttrs: { lang: 'ru' },
      title: 'КЕГЭ',
      meta: [
        { name: 'viewport', content: 'width=device-width, initial-scale=1' },
        { name: 'description', content: 'Тренировочная платформа ЕГЭ по информатике (КЕГЭ)' }
      ],
      link: [
        { rel: 'icon', type: 'image/svg+xml', href: '/favicon.svg' },
        { rel: 'icon', type: 'image/x-icon', href: '/favicon.ico' }
      ]
    }
  },

  css: ['~/assets/css/main.css', 'katex/dist/katex.min.css'],

  // MathLive регистрирует кастомный элемент `<math-field>`; Vue не должен
  // пытаться разрешить его как свой компонент.
  vue: {
    compilerOptions: {
      isCustomElement: (tag: string) => tag === 'math-field'
    }
  },

  colorMode: {
    preference: 'system',
    fallback: 'light'
  },

  runtimeConfig: {
    public: {
      // Базовый URL бэкенда. Переопределяется через NUXT_PUBLIC_API_BASE
      apiBase: process.env.NUXT_PUBLIC_API_BASE || 'http://localhost:8000'
    }
  },

  compatibilityDate: '2026-06-30',

  // Nitro заранее сжимает статику (JS/CSS/шрифты) в .gz/.br при сборке и отдаёт
  // её уже сжатой. Без этого 15 МБ ассетов уходят в браузер как есть — главная
  // причина долгой первой загрузки на мобильном интернете.
  nitro: {
    compressPublicAssets: true
  },

  // katex импортируется лениво из app/utils/sanitize.ts; без pre-bundle
  // Vite находит его только во время выполнения в dev-режиме и заставляет
  // перезагружать страницу. Пакеты prosemirror добавлены для богатого
  // редактора UEditor (иначе «Adding different instances of a keyed plugin»).
  vite: {
    optimizeDeps: {
      include: [
        'katex',
        // MathLive грузится лениво (диалог формулы) — предсобираем, иначе
        // dev-сервер перезагружает страницу при первом открытии диалога.
        'mathlive',
        '@nuxt/ui > prosemirror-state',
        '@nuxt/ui > prosemirror-transform',
        '@nuxt/ui > prosemirror-model',
        '@nuxt/ui > prosemirror-view',
        '@nuxt/ui > prosemirror-gapcursor'
      ]
    }
  },

  eslint: {
    config: {
      stylistic: {
        commaDangle: 'never',
        braceStyle: '1tbs'
      }
    }
  },

  // Иконки берём из локального пакета @iconify-json/lucide, а не с api.iconify.design.
  // Иначе при недоступном внешнем API весь интерфейс остаётся без иконок.
  icon: {
    provider: 'none',
    clientBundle: {
      // По умолчанию сканер не смотрит в .ts-файлы. Из-за этого иконки,
      // заданные только в composable/константах (меню сайдбара, таблицы),
      // не попадали в клиентский бандл. Добавляем ts/js в обход.
      scan: {
        globInclude: ['**/*.{vue,jsx,tsx,js,ts,md,mdc,mdx,yml,yaml}']
      },
      sizeLimitKb: 512
    }
  }
})
