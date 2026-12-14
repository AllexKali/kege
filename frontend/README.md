# KEGE Frontend

Frontend платформы КЕГЭ на **Nuxt 4** + **Nuxt UI v4** (SPA-режим, JWT в
localStorage).

## Запуск

```bash
cd frontend
npm install
npm run dev
```

Приложение откроется на http://localhost:3000 и обращается к backend'у на
http://localhost:8000 (его нужно поднять, например `docker compose up -d` в корне
репозитория).

## Переменные окружения

Скопируйте `.env.example` в `.env` при необходимости:

```
NUXT_PUBLIC_API_BASE=http://localhost:8000
```

`NUXT_PUBLIC_API_BASE` — адрес backend API, к которому обращается браузер.

## Rich-редактор и формулы

Редактор заданий — `@nuxt/ui` **UEditor** (TipTap/ProseMirror) в обёртке
`app/components/RichTextEditor.vue`. Поддерживаются изображения, таблицы и
формулы.

Формулы:

- ввод — диалог `MathFormulaDialog.vue` на **MathLive** (`<math-field>`,
  зарегистрирован как custom element в `nuxt.config.ts`);
- хранение — LaTeX (`\( … \)` / `\[ … \]`);
- отображение — **KaTeX** (`katex/dist/katex.min.css` подключается в
  `nuxt.config.ts`, рендер — `app/utils/mathFormula.ts` и `sanitize.ts`).

Иконки берутся офлайн из `@iconify-json/lucide` (`icon.provider = 'none'`).
Каталоги `public/tinymce` и `public/katex` остались от прежнего редактора и не
используются.

## Скрипты

| Скрипт | Назначение |
|--------|-----------|
| `npm run dev` | dev-сервер с HMR на :3000 |
| `npm run build` | production-сборка в `.output/` |
| `npm run generate` | статическая генерация (SPA) |
| `npm run preview` | предпросмотр production-сборки |
| `npm run lint` | ESLint |
| `npm run typecheck` | проверка типов (`nuxt typecheck` / `vue-tsc`) |
| `npm run test` | тесты (`vitest run`) |
| `npm run test:watch` | тесты в watch-режиме |

## Структура

```
frontend/
  app/
    app.vue                 # UApp + NuxtLayout + NuxtPage
    app.config.ts           # тема Nuxt UI (primary/neutral)
    assets/css/main.css     # Tailwind + Nuxt UI
    components/             # Answer* (виджеты Части 1 и 2), AttemptReview,
                            # TaskForm/TaskEditor/ScoringConfigEditor,
                            # Review* (проверка), модалки групп/учеников/
                            # вариантов/назначений/JSON-импорта/ФИПИ
    composables/            # useApi, useAuth, use*Api по доменам,
                            # useNavigation, useResolvedHtml, useSubjectColors
    layouts/                # default (публичный), dashboard (кабинет)
    middleware/auth.global.ts
    pages/                  # index, login, dashboard/*, exam/[assignmentId]
    plugins/                # клиентские плагины (восстановление токена и т.п.)
    types/api.ts            # типы ответов backend
    utils/                  # answerWidgets, answers, taskSpec, variantDocument,
                            # sanitize, richText, datetime, examTimer, mastery,
                            # httpRetry, connectionKeepalive, homework и др.
  tests/                    # vitest (*.spec.ts)
  vitest.config.ts          # happy-dom + vue-плагин
  nuxt.config.ts
```

Подробнее о страницах, ролях и взаимодействии с API —
[`../docs/frontend-architecture.md`](../docs/frontend-architecture.md).

## Страницы

| Маршрут | Роли | Назначение |
|---------|------|------------|
| `/login` | все | Вход |
| `/dashboard` | авторизованные | Обзор с быстрыми ссылками по роли |
| `/dashboard/groups` | teacher/admin; student — свои группы | Группы и инвайт-коды |
| `/dashboard/students`, `/dashboard/students/[id]` | teacher/admin | Ученики, профиль, аналитика |
| `/dashboard/variants`, `/dashboard/variants/[id]` | teacher/admin | Варианты КИМ и их задания |
| `/dashboard/knowledge`, `/dashboard/knowledge-group` | teacher/admin | База знаний и стимулы |
| `/dashboard/task` | teacher/admin | Карточка/редактор задания |
| `/dashboard/assignments`, `/dashboard/assignments/[id]` | авторизованные (staff — управление, student — прохождение) | Назначения и попытка |
| `/dashboard/results`, `/dashboard/results/[attemptId]` | student | Результаты и разбор |
| `/dashboard/reviews`, `/dashboard/reviews/[answerId]` | teacher/admin | Очередь и экран проверки Части 2 |
| `/dashboard/analytics`, `/dashboard/task-mastery` | teacher/admin | Аналитика и успешность по номерам |
| `/dashboard/calendar` | авторизованные (создание/правка — teacher/admin) | Календарь занятий и ДЗ |
| `/dashboard/score-scales` | teacher/admin | Шкалы перевода баллов |
| `/dashboard/subjects` | admin | Предметы и профили |
| `/dashboard/users` | admin | Пользователи |
| `/dashboard/notifications` | student/teacher/admin | Лента уведомлений |
| `/dashboard/profile` | авторизованные | Профиль и смена пароля |
| `/exam/[assignmentId]` | student | Станция КЕГЭ (полноэкранный режим `simulation`) |

Guard маршрутов и ролей — `app/middleware/auth.global.ts` (роли проверяются по
`meta.roles`).

## Тесты

```bash
npm run test
```

Vitest + happy-dom; Nuxt-рантайм не поднимается, тестируются чистая логика
(`utils/*.ts`) и компоненты-виджеты. Конфигурация — `vitest.config.ts`.
