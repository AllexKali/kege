/**
 * Локальные черновики ответов ученика.
 *
 * Зачем: сервер может быть временно недоступен (обрыв связи, перезапуск
 * контейнера, сброс NAT). Кнопка «Сохранить» тогда не должна терять введённый
 * ответ. Мы храним снимок ответов в localStorage и отдельно отмечаем задания,
 * которые ещё не подтверждены сервером. После восстановления связи страница
 * отправляет только `pending`-ответы и очищает черновик.
 *
 * Модуль не зависит от Nuxt и покрыт unit-тестами
 * (`frontend/tests/attemptDraftStorage.spec.ts`). Ключи ответов здесь не
 * хранятся: проверка по-прежнему выполняется только на backend.
 */

export interface DraftAnswer {
  user_answer: string
  payload?: Record<string, unknown> | null
  /** Дополнительные каналы сдачи (docs/student-submissions.md). */
  comment?: string | null
  code?: string | null
  code_language?: string | null
}

export interface AttemptDraft {
  version: 1
  attemptId: string
  assignmentId: number | null
  savedAt: number
  /** Задания, ответы по которым ещё не подтверждены сервером. */
  pending: string[]
  answers: Record<string, DraftAnswer>
}

export interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem(key: string): void
  key(index: number): string | null
  readonly length: number
}

const PREFIX = 'kege:attempt-draft:v1:'
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000
const MAX_DRAFTS = 20

function draftKey(attemptId: string): string {
  return `${PREFIX}${attemptId}`
}

/** localStorage в браузере; null в SSR/при запрете хранилища. */
export function defaultDraftStorage(): StorageLike | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function normalizeDraft(value: unknown, expectedAttemptId: string): AttemptDraft | null {
  if (!isRecord(value) || value.version !== 1) {
    return null
  }
  if (value.attemptId !== expectedAttemptId || !isRecord(value.answers)) {
    return null
  }
  const answers: Record<string, DraftAnswer> = {}
  for (const [taskId, raw] of Object.entries(value.answers)) {
    if (!isRecord(raw)) {
      continue
    }
    answers[taskId] = {
      user_answer: typeof raw.user_answer === 'string' ? raw.user_answer : '',
      payload: isRecord(raw.payload) ? raw.payload : null
    }
  }
  const pending = Array.isArray(value.pending)
    ? [...new Set(value.pending.filter((id): id is string => typeof id === 'string'))]
        .filter(id => id in answers)
    : []
  const savedAt = typeof value.savedAt === 'number' && Number.isFinite(value.savedAt)
    ? value.savedAt
    : Date.now()
  const assignmentId = typeof value.assignmentId === 'number' ? value.assignmentId : null
  return {
    version: 1,
    attemptId: expectedAttemptId,
    assignmentId,
    savedAt,
    pending,
    answers
  }
}

/** Читает черновик попытки; битые/устаревшие данные удаляет. */
export function readAttemptDraft(
  attemptId: string,
  storage: StorageLike | null = defaultDraftStorage(),
  now = Date.now()
): AttemptDraft | null {
  if (!storage) {
    return null
  }
  const key = draftKey(attemptId)
  let raw: string | null
  try {
    raw = storage.getItem(key)
  } catch {
    return null
  }
  if (!raw) {
    return null
  }
  try {
    const draft = normalizeDraft(JSON.parse(raw), attemptId)
    if (!draft || now - draft.savedAt > MAX_AGE_MS) {
      storage.removeItem(key)
      return null
    }
    return draft
  } catch {
    try {
      storage.removeItem(key)
    } catch {
      // Хранилище недоступно — считаем, что черновика нет.
    }
    return null
  }
}

/** Записывает черновик. Возвращает false, если localStorage недоступен. */
export function writeAttemptDraft(
  draft: AttemptDraft,
  storage: StorageLike | null = defaultDraftStorage(),
  now = Date.now()
): boolean {
  if (!storage) {
    return false
  }
  const pending = [...new Set(draft.pending)].filter(id => id in draft.answers)
  const normalized: AttemptDraft = {
    ...draft,
    version: 1,
    savedAt: now,
    pending
  }
  try {
    storage.setItem(draftKey(draft.attemptId), JSON.stringify(normalized))
    // Чистим после записи: иначе при ровно MAX_DRAFTS старых черновиков
    // новый добавится сверх лимита, и prune будет срабатывать слишком поздно.
    pruneAttemptDrafts(storage, now)
    return true
  } catch {
    return false
  }
}

/** Удаляет черновик попытки после успешной отправки всех ответов. */
export function removeAttemptDraft(
  attemptId: string,
  storage: StorageLike | null = defaultDraftStorage()
): void {
  if (!storage) {
    return
  }
  try {
    storage.removeItem(draftKey(attemptId))
  } catch {
    // Ничего не делаем: ответы уже на сервере.
  }
}

/** Удаляет старые/битые черновики и ограничивает их количество. */
export function pruneAttemptDrafts(
  storage: StorageLike | null = defaultDraftStorage(),
  now = Date.now()
): number {
  if (!storage) {
    return 0
  }
  const entries: { key: string, savedAt: number }[] = []
  let removed = 0
  try {
    // Сначала снимаем список ключей: удаление внутри цикла сдвигает индексы,
    // и часть просроченных записей иначе осталась бы нетронутой.
    const keys: string[] = []
    for (let index = 0; index < storage.length; index += 1) {
      const key = storage.key(index)
      if (key && key.startsWith(PREFIX)) {
        keys.push(key)
      }
    }
    for (const key of keys) {
      const raw = storage.getItem(key)
      if (!raw) {
        continue
      }
      try {
        const parsed = JSON.parse(raw) as { savedAt?: unknown }
        const savedAt = typeof parsed.savedAt === 'number' ? parsed.savedAt : 0
        if (!savedAt || now - savedAt > MAX_AGE_MS) {
          storage.removeItem(key)
          removed += 1
        } else {
          entries.push({ key, savedAt })
        }
      } catch {
        storage.removeItem(key)
        removed += 1
      }
    }
    entries.sort((a, b) => b.savedAt - a.savedAt)
    for (const entry of entries.slice(MAX_DRAFTS)) {
      storage.removeItem(entry.key)
      removed += 1
    }
    return removed
  } catch {
    return 0
  }
}
