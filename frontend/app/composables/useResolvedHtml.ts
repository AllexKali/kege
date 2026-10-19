import type { MaybeRefOrGetter } from 'vue'
import { onScopeDispose, ref, toValue, watch } from 'vue'

/**
 * Разрешение ссылок на медиа собственного хранилища (`/api/v1/media/{id}`).
 *
 * Backend отдаёт медиа только авторизованному пользователю (ТЗ раздел 7),
 * поэтому вставленная в HTML ссылка `<img src="/api/v1/media/…">` не загрузится
 * браузером без заголовка `Authorization`. Здесь такие ссылки скачиваются
 * авторизованным запросом и заменяются на `blob:`-URL.
 *
 * Скачанные объекты кэшируются по id на время сессии, чтобы один и тот же файл
 * не запрашивался повторно в разных местах страницы.
 */
const MEDIA_ID_RE = /\/api\/v1\/media\/([0-9a-fA-F-]{36})/
const blobCache = new Map<string, Promise<string | null>>()

export function useResolvedHtml(source: MaybeRefOrGetter<string | null | undefined>) {
  const config = useRuntimeConfig()
  const token = useState<string | null>('auth_token')

  const resolved = ref(toValue(source) ?? '')
  let requestId = 0

  function objectUrlFor(id: string): Promise<string | null> {
    const cached = blobCache.get(id)
    if (cached) {
      return cached
    }
    const pending = (async () => {
      try {
        const headers = new Headers()
        if (token.value) {
          headers.set('Authorization', `Bearer ${token.value}`)
        }
        const blob = await $fetch<Blob>(`/api/v1/media/${id}`, {
          baseURL: config.public.apiBase,
          responseType: 'blob',
          headers
        })
        return URL.createObjectURL(blob)
      } catch {
        return null
      }
    })()
    blobCache.set(id, pending)
    return pending
  }

  async function run() {
    const currentId = ++requestId
    const html = toValue(source) ?? ''
    if (!import.meta.client || !html.includes('/api/v1/media/')) {
      resolved.value = html
      return
    }

    const holder = document.createElement('div')
    holder.innerHTML = html
    const nodes = Array.from(holder.querySelectorAll('img[src], a[href], source[src]'))

    await Promise.all(nodes.map(async (node) => {
      const attr = node.tagName === 'A' ? 'href' : 'src'
      const raw = node.getAttribute(attr) ?? ''
      const mediaId = raw.match(MEDIA_ID_RE)?.[1]
      if (!mediaId) {
        return
      }
      const objectUrl = await objectUrlFor(mediaId)
      if (objectUrl) {
        node.setAttribute(attr, objectUrl)
      }
    }))

    if (currentId === requestId) {
      resolved.value = holder.innerHTML
    }
  }

  watch(() => toValue(source), run, { immediate: true })
  onScopeDispose(() => {
    requestId++
  })

  return resolved
}

/** Абсолютная ссылка на медиафайл (для вставки в HTML задания). */
export function mediaAbsoluteUrl(id: string): string {
  return `${useRuntimeConfig().public.apiBase}/api/v1/media/${id}`
}
