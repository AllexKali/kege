import type { MaybeRefOrGetter } from 'vue'
import { onScopeDispose, ref, toValue, watch } from 'vue'
import { highlightCode } from '~/utils/highlightCode'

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

/** Атрибут-«якорь»: в нём храним исходную ссылку медиа при подмене на blob. */
export const MEDIA_SRC_ATTR = 'data-kege-media-src'

/** id медиа из ссылки `/api/v1/media/{id}` (или null, если это не наша ссылка). */
export function mediaIdFromUrl(url: string | null | undefined): string | null {
  return (url ?? '').match(MEDIA_ID_RE)?.[1] ?? null
}

/** Авторизованно скачивает медиа и возвращает `blob:`-URL (кэш на сессию). */
export function mediaBlobUrl(id: string): Promise<string | null> {
  if (!id) {
    // Пустой id дал бы запрос `GET /api/v1/media/` и 405.
    return Promise.resolve(null)
  }
  const cached = blobCache.get(id)
  if (cached) {
    return cached
  }
  const config = useRuntimeConfig()
  const token = useState<string | null>('auth_token', () => null)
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
      // Неудачный запрос не кэшируем: токен мог ещё не восстановиться из
      // localStorage, поэтому при следующем показе пробуем снова.
      blobCache.delete(id)
      return null
    }
  })()
  blobCache.set(id, pending)
  return pending
}

/**
 * Подменяет ссылки на медиа (`<img>`, `<a>`, `<source>`) на `blob:`-URL прямо
 * в DOM-узле. Исходная ссылка сохраняется в `data-kege-media-src`, чтобы её
 * можно было вернуть перед сохранением (см. `restoreMediaSrc`).
 */
export async function resolveMediaInElement(root: ParentNode): Promise<void> {
  if (!import.meta.client) {
    return
  }
  const nodes = Array.from(root.querySelectorAll('img[src], a[href], source[src]'))
  await Promise.all(nodes.map(async (node) => {
    const attr = node.tagName === 'A' ? 'href' : 'src'
    const raw = node.getAttribute(attr) ?? ''
    const mediaId = mediaIdFromUrl(raw)
    if (!mediaId) {
      return
    }
    const objectUrl = await mediaBlobUrl(mediaId)
    if (objectUrl) {
      if (!node.hasAttribute(MEDIA_SRC_ATTR)) {
        node.setAttribute(MEDIA_SRC_ATTR, raw)
      }
      node.setAttribute(attr, objectUrl)
    }
  }))
}

/**
 * Возвращает исходные ссылки медиа (обратная операция к `resolveMediaInElement`):
 * `blob:`-URL (и прочие подмены) заменяются на сохранённые в `data-kege-media-src`.
 * Вызывается перед сохранением HTML, чтобы в БД попадали стабильные ссылки.
 */
export function restoreMediaSrc(html: string): string {
  if (typeof DOMParser === 'undefined' || !html.includes(MEDIA_SRC_ATTR)) {
    return html
  }
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  for (const node of Array.from(doc.querySelectorAll(`[${MEDIA_SRC_ATTR}]`))) {
    const original = node.getAttribute(MEDIA_SRC_ATTR)
    if (!original) {
      continue
    }
    const attr = node.tagName === 'A' ? 'href' : 'src'
    node.setAttribute(attr, original)
    node.removeAttribute(MEDIA_SRC_ATTR)
  }
  return doc.body.innerHTML
}

/**
 * Подсвечивает блоки `<pre>` / `<pre><code>` внутри HTML (highlight.js).
 * Уже подсвеченные блоки (с классом `hljs`) пропускаются.
 */
export function highlightCodeBlocks(root: ParentNode): void {
  if (typeof document === 'undefined') {
    return
  }
  for (const pre of Array.from(root.querySelectorAll('pre'))) {
    if (pre.classList.contains('hljs') || pre.querySelector('.hljs')) {
      continue
    }
    const code = pre.querySelector('code')
    const target = code ?? pre
    const text = target.textContent ?? ''
    if (!text.trim()) {
      continue
    }
    const className = code ? code.className : pre.className
    const language = className.match(/\b(?:language|lang)-([a-z0-9+#_-]+)\b/i)?.[1] ?? null
    target.innerHTML = highlightCode(text, language)
    pre.classList.add('hljs')
  }
}

export function useResolvedHtml(source: MaybeRefOrGetter<string | null | undefined>) {
  const resolved = ref(toValue(source) ?? '')
  let requestId = 0

  async function run() {
    const currentId = ++requestId
    const html = toValue(source) ?? ''
    const hasCodeBlock = /<pre[\s>]/i.test(html)
    if (!import.meta.client || (!html.includes('/api/v1/media/') && !hasCodeBlock)) {
      resolved.value = html
      return
    }

    const holder = document.createElement('div')
    holder.innerHTML = html
    highlightCodeBlocks(holder)
    await resolveMediaInElement(holder)
    // Служебный якорь `data-kege-media-src` нужен только для возврата ссылок
    // при сохранении — в показываемый HTML он не попадает.
    holder.querySelectorAll(`[${MEDIA_SRC_ATTR}]`).forEach((node) => {
      node.removeAttribute(MEDIA_SRC_ATTR)
    })
    const output = holder.innerHTML

    if (currentId === requestId) {
      // Наружу отдаём HTML с blob-ссылками: значение уходит в `v-html`, где
      // браузер грузит `<img src>` без заголовка `Authorization`, поэтому
      // исходные `/api/v1/media/…` здесь показать нельзя.
      resolved.value = output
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
