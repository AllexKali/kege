type RequestOptions = Parameters<typeof $fetch>[1]

/**
 * Тонкая обёртка над $fetch: подставляет baseURL backend'а
 * и заголовок Authorization с JWT текущего пользователя.
 */
export function useApi() {
  const config = useRuntimeConfig()
  const token = useState<string | null>('auth_token')

  function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const headers = new Headers((options?.headers as HeadersInit) || undefined)
    if (token.value) {
      headers.set('Authorization', `Bearer ${token.value}`)
    }
    return $fetch<T>(path, {
      baseURL: config.public.apiBase,
      ...options,
      headers
    })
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
  const error = err as { data?: { detail?: unknown }, message?: string }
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
  return error?.message || fallback
}
