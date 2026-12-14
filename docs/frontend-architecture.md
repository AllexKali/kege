# Архитектура frontend KEGE Platform

Статус: **актуально для `v0.20.0` (ветка `main`)**.

Аудитория: разработчики frontend, системные аналитики, тестировщики.
Связанные документы: [`backend-architecture.md`](backend-architecture.md),
[`api-overview.md`](api-overview.md), [`testing.md`](testing.md),
[`../frontend/README.md`](../frontend/README.md).

---

## 1. Стек и принципы

| Компонент | Версия / библиотека | Назначение |
|-----------|---------------------|------------|
| Framework | Nuxt 4 | Маршрутизация, сборка, dev-сервер |
| UI | Nuxt UI v4 | Компоненты, темы, иконки |
| CSS | Tailwind CSS v4 | Утилитарная стилизация |
| Язык | Vue 3 + TypeScript | SPA на клиенте |
| Состояние | composables + `useState` | Без Pinia/Vuex |
| HTTP | `$fetch` через `useApi` | JWT, повторы, единая обработка ошибок |
| Редактор | `@nuxt/ui` UEditor (TipTap/ProseMirror) | Rich-текст заданий |
| Формулы | MathLive + KaTeX | Ввод и рендер формул |
| Графики | Chart.js + `vue-chartjs` | Аналитика и mastery |
| Тесты | Vitest + happy-dom | Логика и компоненты |

Принципы:

- **SPA без SSR** (`ssr: false` в `nuxt.config.ts`): весь рендер на клиенте,
  авторизация по Bearer-токену.
- Backend — единственный источник истины; frontend не дублирует бизнес-правила,
  кроме локальной проверки форм и удобных пресетов (например,
  `utils/taskSpec.ts`).
- Общие сетевые правила (базовый URL, заголовок `Authorization`, повторы) живут
  в `useApi`, а не в каждой странице.

---

## 2. Структура

```
frontend/
├── nuxt.config.ts        # SPA, тема, icon bundle, vite optimizeDeps, nitro compress
├── vitest.config.ts      # happy-dom, alias ~/@ -> app/
├── app/
│   ├── app.vue           # UApp + NuxtLayout + NuxtPage
│   ├── app.config.ts     # цвета Nuxt UI
│   ├── assets/css/       # main.css (Tailwind + Nuxt UI)
│   ├── components/       # ~50 компонентов (см. §5)
│   ├── composables/      # useApi, useAuth, use*Api, useNavigation, ...
│   ├── layouts/          # default.vue (публичный), dashboard.vue (кабинет)
│   ├── middleware/       # auth.global.ts
│   ├── pages/            # index, login, dashboard/*, exam/[assignmentId], report/[token]
│   ├── plugins/          # клиентские плагины
│   ├── types/api.ts      # типы DTO backend
│   └── utils/            # чистая логика (см. §7)
└── tests/                # *.spec.ts (Vitest)
```

---

## 3. Маршрутизация и роли

- `pages/index.vue` — корневой маршрут-заглушка; редирект (`/dashboard` при
  токене, иначе `/login`) выполняет глобальный middleware.
- `pages/login.vue` — публичная страница входа (`layout: default`).
- `pages/dashboard.vue` + `pages/dashboard/**` — кабинет в `layout: dashboard`.
- `pages/exam/[assignmentId].vue` — станция КЕГЭ, `layout: false`
  (полноэкранный режим).
- `pages/report/[token].vue` — публичный snapshot-отчёт для родителя, `layout: false`
  и `public: true`; страница не требует JWT и показывает только разделы,
  включённые в снимок.

В `pages/dashboard/students/[id].vue` расположен индивидуальный журнал:
настраиваемый период с предыдущим сравнением, результаты, динамика, домашние
задания, длительность попыток, календарные записи посещения и оценок, шкала,
сообщение родителю и управление публичными snapshot-ссылками.

Guard — `middleware/auth.global.ts`:

1. восстанавливает токен из localStorage;
2. защищённые страницы без токена уводят на `/login?redirect=...`;
3. если профиль ещё не загружен, вызывает `auth.fetchMe()`; при сетевой ошибке
   токен **не** очищается (иначе весь класс «вылетает» при коротком сбое);
4. проверяет `meta.roles` и уводит на `/dashboard`, если роли нет.

Роли страниц задаются через `definePageMeta({ roles: [...] })`; актуальный
список — в [`../frontend/README.md`](../frontend/README.md#страницы).

---

## 4. Авторизация и API

### 4.1. `useAuth`

- хранит `auth_token` в `useState` и localStorage;
- `login()` вызывает `POST /api/v1/auth/login` (form-data, не JSON);
- `fetchMe()` загружает `GET /api/v1/auth/me`; очищает токен только при
  `401/403`;
- `logout()` удаляет токен и пользователя;
- роли и `must_change_password` доступны через computed-поля.

### 4.2. `useApi`

Тонкая обёртка над `$fetch`:

- подставляет `baseURL` из `runtimeConfig.public.apiBase`
  (`NUXT_PUBLIC_API_BASE`);
- добавляет `Authorization: Bearer <token>`;
- управляет повторами через `utils/httpRetry.ts`: по умолчанию повторяются
  только `GET/HEAD`; для идемпотентных операций попытки (`start`, `answers`,
  `check`, `submit`) повтор включается явно;
- повторяет при сетевом обрыве и ответах `408/425/429/502/503/504`, с
  экспоненциальной задержкой, джиттером и учётом `Retry-After`;
- `downloadFile()` скачивает бинарный ответ с JWT и инициирует сохранение.

`apiErrorMessage()` достаёт человекочитаемый `detail` из ошибки FastAPI.

### 4.3. Доменные composables

По одному на домен: `useUsersApi`, `useGroupsApi`, `useVariantsApi`,
`useAssignmentsApi`, `useAttemptsApi`, `useAnalyticsApi`, `useConstructorApi`,
`useKnowledgeApi`, `useReviewsApi`, `useScoreScalesApi`, `useSubjectsApi`,
`useCalendarApi`, `useNotificationsApi`, `useStudentReportsApi`. Последний
объединяет API индивидуального журнала ученика, ручных записей, шкалы,
сообщения родителю и создания/отзыва публичных отчётов. Они не хранят глобальное состояние, а
возвращают функции запросов; состояние страницы остаётся в `ref`/`reactive`
самой страницы.

---

## 5. Компоненты

| Группа | Компоненты | Назначение |
|--------|------------|------------|
| Ответы ученика | `AnswerWidget`, `AnswerExtended`, `AnswerMatching`, `AnswerMultiSelect`, `AnswerSequenceOrder`, `AnswerShortText`, `AnswerTable`, `AnswerPlanEditor` | Диспетчер по `answer_type` и виджеты Части 1/2 |
| Задания | `TaskForm`, `TaskEditor`, `TaskSpecEditor`, `ScoringConfigEditor`, `RichTextEditor`, `MathFormulaDialog` | Создание/правка задания, разметка, правила проверки |
| Проверка | `AttemptReview`, `ReviewAnswerView`, `ReviewScorePanel`, `ReviewImageViewer`, `ResubmitPart2Modal` | Разбор попытки, очередь и экран проверки, аннотации |
| Варианты и назначения | `AssignmentModal`, `VariantCreateModal`, `VariantImportModal`, `VariantJsonImportModal`, `VariantIntro` | Создание/импорт вариантов, выдача назначений |
| Пользователи и группы | `GroupFormModal`, `GroupMembersModal`, `JoinGroupModal`, `StudentCreateModal`, `StudentBulkCreateModal`, `StudentPasswordModal`, `StudentProfileModal`, `StudentAnalyticsModal`, `UserCreateModal`, `UserPasswordModal`, `UserRoleModal`, `UserUsernameModal`, `TeacherSubjectsModal`, `AddStudentToGroupModal`, `CredentialsResultModal`, `PasswordPolicyFields` | Управление людьми и доступами |
| База знаний | `KnowledgeTaskPickerModal`, `KnowledgeFipiImportModal`, `SubjectPicker` | Выбор заданий, импорт ФИПИ, предмет |
| Аналитика | `analytics/*`, `DashboardMiniCalendar` | Графики, таблицы, мини-календарь |
| Общее | `AppLogo`, `SiteFooter`, `PlaceholderPage`, `ConfirmModal`, `TaskHtml` | Каркас и мелочи |

Правила:

- компонент получает данные через props и отдаёт события (`emit`), а не ходит в
  API сам (исключение — модалки, которые сами сохраняют форму);
- HTML условий задания выводится только через `TaskHtml` / `useResolvedHtml`,
  которые санитизируют вход (`utils/sanitize.ts`) и рендерят формулы KaTeX;
- виджеты ответа не знают о backend: они работают со строкой `user_answer` и
  структурой `answer_spec` (кодирование/декодирование — `utils/answerWidgets.ts`).

---

## 6. Станция КЕГЭ (`/exam/[assignmentId]`)

Отдельный полноэкранный сценарий для назначений с `mode = simulation`:

1. бланк регистрации (13 цифр в три поля 1 + 6 + 6);
2. инструкция (постранично);
3. подтверждение бланка и номера КИМ (`external_kim`);
4. код активации `1597` → `POST /api/v1/attempts/start`;
5. экзамен: шапка с таймером и полноэкранным режимом, вертикальный список
   заданий, поле ответа, «Очистить», «Сохранить ответ», навигация;
6. сдача (`POST /submit`) и итоговая таблица (первичный/тестовый балл, ответы
   по заданиям).

Ответы сохраняются через `PUT /answers` и дублируются в localStorage
(`utils/attemptDraftStorage.ts`), чтобы пережить перезагрузку страницы. Таймер
(`utils/examTimer.ts`) учитывает `duration_minutes` назначения, но не выходит за
`deadline`; по истечении выполняется автосдача.

---

## 7. Утилиты (чистая логика)

| Файл | Что делает |
|------|------------|
| `answerWidgets.ts` | Кодирование/декодирование `user_answer` для типов ответов |
| `answers.ts` | Конфигурация таблиц №25–27, форматирование строк ответа |
| `taskSpec.ts` | Фронтенд-зеркало валидации задания и пресеты `scoring_config` |
| `variantDocument.ts` | Разбор/проверка файла обмена `kege-variant/1` |
| `sanitize.ts` | Санитизация HTML и рендер формул (KaTeX) |
| `richText.ts` | Нормализация HTML редактора |
| `mathFormula.ts` | LaTeX ↔ MathLive |
| `datetime.ts` | Naive UTC ↔ локальное время |
| `studentJournal.ts` | Границы текущего/предыдущего периода журнала и exclusive end календаря |
| `examTimer.ts` | Расчёт оставшегося времени и границ экзамена |
| `attemptDraftStorage.ts` | Черновики ответов в localStorage |
| `httpRetry.ts` | Политика повторов для `useApi` |
| `connectionKeepalive.ts` | Периодический `/nginx-health` для удержания NAT-сессии |
| `mastery.ts`, `charts.ts`, `chartSetup.ts` | Данные и графики отчёта mastery |
| `homework.ts`, `plural.ts`, `password.ts`, `files.ts`, `review.ts`, `stimulus.ts`, `subjectColors.ts`, `subjects.ts`, `roles.ts`, `table.ts` | Прикладные помощники |

Утилиты не зависят от Nuxt-рантайма (кроме явных импортов), поэтому покрыты
Vitest без поднятия приложения.

---

## 8. Оформление и UX

- Тема Nuxt UI настраивается в `app.config.ts` (primary/neutral), тёмная/светлая
  схема — по системной настройке.
- Иконки — только локальный бандл `@iconify-json/lucide`
  (`icon.provider = 'none'`); `clientBundle.scan` расширен на `.ts`/`.js`, чтобы
  иконки из composable/констант попадали в сборку.
- Цвета предметов и статусов централизованы в `utils/subjectColors.ts` и
  `utils/review.ts`.
- Числа, даты и длительности форматируются через `utils/plural.ts` и
  `utils/datetime.ts`.
- Интерфейс рассчитан на планшеты и ноутбуки; станция КЕГЭ поддерживает
  полноэкранный режим.

---

## 9. Тестирование

- `npm run test` — Vitest (`vitest run`), окружение `happy-dom`.
- Тестируются чистая логика и виджеты: `answerWidgets`, `answers`,
  `taskSpec`, `variantDocument`, `sanitize`, `richText`, `mathFormula`,
  `datetime`, `examTimer`, `attemptDraftStorage`, `httpRetry`, `mastery`,
  `homework`, `subjectColors`, `stimulus`, `review`, `reviewImageViewer`,
  `useResolvedHtml`, `connectionKeepalive`.
- Nuxt-рантайм в тестах не поднимается: модули используют явные импорты, alias
  `~`/`@` указывает на `app/`.
- Проверка типов — `npx vue-tsc --noEmit` (или `npm run typecheck`), линтер —
  `npm run lint`.

Подробнее о полном наборе проверок — [`testing.md`](testing.md).
