import {
  resolveRetryPolicy,
  withRetry,
  type RetryOption
} from '~/utils/httpRetry'

type FetchOptions = Exclude<Parameters<typeof $fetch>[1], undefined>

/**
 * Опции запроса: обычные опции `$fetch` плюс управление повторами.
 *
 * `retryPolicy` не задан — повторяем только GET/HEAD (безопасно).
 * `true` — политика по умолчанию; объект — свои задержки/число попыток;
 * `false` — выключить повторы. Для POST/PUT повтор включается только там,
 * где backend гарантирует идемпотентность.
 */
export type RequestOptions = FetchOptions & {
  retryPolicy?: RetryOption
}

/**
 * Тонкая обёртка над $fetch: подставляет baseURL backend'а
 * и заголовок Authorization с JWT текущего пользователя.
 */
export function useApi() {
  const config = useRuntimeConfig()
  const token = useState<string | null>('auth_token')

  function buildHeaders(options?: RequestOptions): Headers {
    const headers = new Headers((options?.headers as HeadersInit) || undefined)
    if (token.value) {
      headers.set('Authorization', `Bearer ${token.value}`)
    }
    return headers
  }

  /**
   * Повторяет запрос при сетевом обрыве и временных ответах сервера
   * (408/425/429/502/503/504), с экспоненциальной задержкой и джиттером.
   *
   * Встроенный retry из ofetch отключён (`retry: false`), чтобы политика
   * была одна и предсказуемая: иначе GET незаметно повторялся бы дважды,
   * а POST — ни разу.
   */
  async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const { retryPolicy, ...fetchOptions } = options
    const method = String(fetchOptions.method ?? 'GET').toUpperCase()
    const policy = resolveRetryPolicy(method, retryPolicy)
    const init = {
      baseURL: config.public.apiBase,
      ...fetchOptions,
      headers: buildHeaders(options),
      retry: false as const
    }

    const send = () => $fetch<T>(path, init)
    if (!policy) {
      return send()
    }
    return withRetry(send, policy, {
      // В dev видно, что запрос не потерян, а повторяется.
      onRetry: import.meta.dev
        ? (err, attempt, delayMs) => {
            console.warn(
              `[api] ${method} ${path}: попытка ${attempt + 1}/${policy.attempts} через ${delayMs} мс`,
              err
            )
          }
        : undefined
    })
  }

  /**
   * Скачивает файл с backend'а (с JWT) и инициирует сохранение в браузере.
   * Нужен там, где обычная ссылка <a href> не отправит заголовок Authorization.
   */
  async function downloadFile(path: string, filename: string): Promise<void> {
    const blob = await request<Blob>(path, { responseType: 'blob' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  return { request, downloadFile }
}

/** Достаёт человекочитаемое сообщение из ошибки FastAPI ($fetch). */
export function apiErrorMessage(err: unknown, fallback = 'Произошла ошибка'): string {
  const error = err as {
    data?: { detail?: unknown }
    message?: string
    response?: unknown
    status?: unknown
    statusCode?: unknown
  }
  const detail = error?.data?.detail
  if (typeof detail === 'string') {
    return detail
  }
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0] as { msg?: unknown }
    if (first && typeof first.msg === 'string') {
      return first.msg
    }
  }
  // Сетевая ошибка (нет ответа сервера) — не показываем техническое
  // «Failed to fetch», объясняем понятнее.
  if (!error?.response && !error?.status && !error?.statusCode) {
    return 'Сервер не отвечает. Проверьте соединение и повторите попытку'
  }
  return error?.message || fallback
}

/** Машиночитаемый код ошибки API, если сервер его возвращает. */
export function apiErrorCode(err: unknown): string | null {
  const error = err as {
    code?: unknown
    data?: { code?: unknown, detail?: unknown }
  }
  const detail = error?.data?.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const code = (detail as { code?: unknown }).code
    if (typeof code === 'string') {
      return code
    }
  }
  if (typeof error?.data?.code === 'string') {
    return error.data.code
  }
  return typeof error?.code === 'string' ? error.code : null
}
