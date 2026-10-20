type RequestOptions = Parameters<typeof $fetch>[1]

/**
 * Тонкая обёртка над $fetch: подставляет baseURL backend'а
 * и заголовок Authorization с JWT текущего пользователя.
 */
export function useApi() {
  const config = useRuntimeConfig()
  const token = useState<string | null>('auth_token')

  /**
   * Повтор при сетевой ошибке («Failed to fetch»): backend мог перезапускаться
   * (reload в dev), и тогда первый запрос уходит «в пустоту». HTTP-ошибки
   * (4xx/5xx) не повторяем — это осмысленный ответ сервера.
   */
  function isNetworkFailure(err: unknown): boolean {
    const error = err as { response?: unknown, status?: unknown, statusCode?: unknown }
    if (error?.response || error?.status || error?.statusCode) {
      return false
    }
    return true
  }

  async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const headers = new Headers((options?.headers as HeadersInit) || undefined)
    if (token.value) {
      headers.set('Authorization', `Bearer ${token.value}`)
    }
    const init = {
      baseURL: config.public.apiBase,
      ...options,
      headers
    }
    const attempts = 2
    for (let attempt = 1; ; attempt += 1) {
      try {
        return await $fetch<T>(path, init)
      } catch (err) {
        if (attempt < attempts && isNetworkFailure(err)) {
          await new Promise(resolve => setTimeout(resolve, 400))
          continue
        }
        throw err
      }
    }
  }

  /**
   * Скачивает файл с backend'а (с JWT) и инициирует сохранение в браузере.
   * Нужен там, где обычная ссылка <a href> не отправит заголовок Authorization.
   */
  async function downloadFile(path: string, filename: string): Promise<void> {
    const headers = new Headers()
    if (token.value) {
      headers.set('Authorization', `Bearer ${token.value}`)
    }
    const blob = await $fetch<Blob>(path, {
      baseURL: config.public.apiBase,
      responseType: 'blob',
      headers
    })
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
