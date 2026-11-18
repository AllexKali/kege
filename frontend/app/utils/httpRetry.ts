/**
 * Политика повторов HTTP-запросов на клиенте.
 *
 * Зачем: соединение браузер↔nginx может оборваться на транспортном уровне
 * (`NS_ERROR_NET_RESET`, `NS_BINDING_ABORTED`, сброс NAT, кратковременный
 * перезапуск контейнера).
 * Такой обрыв не виден ни в логах приложения, ни в Grafana, но для ученика это
 * потерянный сохранённый ответ или ошибка при сдаче работы. Повтор делает сбой
 * незаметным — при условии, что запрос идемпотентен.
 *
 * Модуль намеренно не зависит от Nuxt: логику покрывают unit-тесты
 * (`frontend/tests/httpRetry.spec.ts`).
 */

export interface RetryPolicy {
  /** Общее число попыток, включая первую. */
  attempts: number
  /** Базовая задержка перед первым повтором, мс. */
  baseDelayMs: number
  /** Верхняя граница задержки, мс. */
  maxDelayMs: number
}

export type RetryOption = boolean | Partial<RetryPolicy>

/**
 * HTTP-коды, при которых имеет смысл повторить запрос: сервер явно говорит
 * «попробуй ещё раз» (408/425/429/502/503/504). Остальные 4xx — осмысленный
 * ответ, а 500 — ошибка кода, которую повтор только замаскирует.
 */
export const RETRYABLE_STATUSES: ReadonlySet<number> = new Set([408, 425, 429, 502, 503, 504])

export const DEFAULT_RETRY_POLICY: RetryPolicy = {
  attempts: 4,
  baseDelayMs: 400,
  maxDelayMs: 4000
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/**
 * Возвращает политику повторов для метода или `null`, если повтор выключен.
 *
 * По умолчанию повторяются только безопасные методы (GET/HEAD). Для
 * изменяющих запросов повтор включает вызывающий код — и только там, где
 * сервер гарантирует идемпотентность (upsert ответов, идемпотентная сдача).
 */
export function resolveRetryPolicy(method: string, retry?: RetryOption): RetryPolicy | null {
  const upper = method.toUpperCase()
  const enabled = retry === undefined
    ? upper === 'GET' || upper === 'HEAD'
    : retry !== false
  if (!enabled) {
    return null
  }
  const overrides = typeof retry === 'object' ? retry : {}
  return {
    attempts: clamp(Math.round(overrides.attempts ?? DEFAULT_RETRY_POLICY.attempts), 1, 6),
    baseDelayMs: clamp(overrides.baseDelayMs ?? DEFAULT_RETRY_POLICY.baseDelayMs, 0, 10_000),
    maxDelayMs: clamp(overrides.maxDelayMs ?? DEFAULT_RETRY_POLICY.maxDelayMs, 0, 30_000)
  }
}

/** HTTP-код из ошибки `$fetch` (у сетевого обрыва его нет). */
export function httpStatus(err: unknown): number | null {
  const error = err as {
    status?: unknown
    statusCode?: unknown
    response?: { status?: unknown }
  } | null | undefined
  const raw = error?.response?.status ?? error?.statusCode ?? error?.status
  const status = Number(raw)
  return Number.isFinite(status) && status > 0 ? status : null
}

/**
 * Firefox: запрос отменён самим браузером (возврат на вкладку, сворачивание,
 * обрыв) и отдаётся `NS_BINDING_ABORTED`. Это не осознанная отмена
 * пользователем, поэтому такой запрос имеет смысл повторить.
 */
export function isBindingAborted(err: unknown): boolean {
  const error = err as {
    name?: unknown
    message?: unknown
    code?: unknown
    cause?: { name?: unknown, message?: unknown, code?: unknown }
  } | null | undefined
  const parts = [
    error?.name,
    error?.message,
    error?.code,
    error?.cause?.name,
    error?.cause?.message,
    error?.cause?.code
  ]
  return parts.some(part => typeof part === 'string' && part.includes('NS_BINDING_ABORTED'))
}

/** Отмена запроса (навигация, `AbortController`) — повторять нельзя. */
export function isAbortError(err: unknown): boolean {
  if (isBindingAborted(err)) {
    return false
  }
  const error = err as {
    name?: unknown
    code?: unknown
    cause?: { name?: unknown }
  } | null | undefined
  return error?.name === 'AbortError'
    || error?.code === 'ABORT_ERR'
    || error?.cause?.name === 'AbortError'
}

/**
 * Сетевой обрыв или временный ответ сервера — то, что имеет смысл повторить.
 * Любая ошибка без HTTP-кода считается сетевой: `$fetch` бросает её, когда
 * соединение не установлено или оборвано.
 */
export function isRetryableError(err: unknown): boolean {
  if (isBindingAborted(err)) {
    return true
  }
  if (isAbortError(err)) {
    return false
  }
  const status = httpStatus(err)
  return status === null ? true : RETRYABLE_STATUSES.has(status)
}

/**
 * `Retry-After` (его отдаёт backend при 503 «База данных занята») превращаем
 * в миллисекунды. Поддерживаются и секунды, и HTTP-дата.
 */
export function parseRetryAfterMs(value: string | null | undefined, now: number = Date.now()): number | null {
  if (!value) {
    return null
  }
  const seconds = Number(value)
  if (Number.isFinite(seconds) && seconds >= 0) {
    return Math.round(seconds * 1000)
  }
  const date = Date.parse(value)
  if (Number.isNaN(date)) {
    return null
  }
  return Math.max(0, date - now)
}

/** Достаёт заголовок `Retry-After` из ошибки `$fetch`. */
export function retryAfterHeader(err: unknown): string | null {
  const headers = (err as { response?: { headers?: unknown } } | null | undefined)?.response?.headers
  if (!headers) {
    return null
  }
  if (typeof (headers as Headers).get === 'function') {
    return (headers as Headers).get('retry-after')
  }
  const record = headers as Record<string, string | undefined>
  return record['retry-after'] ?? record['Retry-After'] ?? null
}

/**
 * Задержка перед повтором: экспоненциальный рост с джиттером, чтобы класс из
 * 30 учеников не бил по серверу синхронно. `Retry-After` имеет приоритет, но
 * тоже ограничен `maxDelayMs`.
 */
export function retryDelayMs(
  attempt: number,
  policy: RetryPolicy,
  retryAfterMs: number | null = null,
  random: () => number = Math.random
): number {
  const exponential = policy.baseDelayMs * 2 ** Math.max(0, attempt - 1)
  const base = Math.min(policy.maxDelayMs, retryAfterMs ?? exponential)
  const jitter = Math.round(base * 0.25 * random())
  return Math.min(policy.maxDelayMs, base + jitter)
}

export interface RetryHooks {
  /** Замена `setTimeout` в тестах. */
  sleep?: (delayMs: number) => Promise<void>
  /** Вызывается перед каждой повторной попыткой (для логов/метрик). */
  onRetry?: (err: unknown, attempt: number, delayMs: number) => void
}

/**
 * Выполняет операцию, повторяя её по политике. Первая попытка — `attempt = 1`,
 * после неё задержка считается по `retryDelayMs`.
 */
export async function withRetry<T>(
  operation: () => Promise<T>,
  policy: RetryPolicy,
  hooks: RetryHooks = {}
): Promise<T> {
  const sleep = hooks.sleep ?? ((delayMs: number) => new Promise<void>(resolve => setTimeout(resolve, delayMs)))
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await operation()
    } catch (err) {
      if (attempt >= policy.attempts || !isRetryableError(err)) {
        throw err
      }
      const delay = retryDelayMs(attempt, policy, parseRetryAfterMs(retryAfterHeader(err)))
      hooks.onRetry?.(err, attempt, delay)
      await sleep(delay)
    }
  }
}
