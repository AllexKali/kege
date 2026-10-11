const FORBIDDEN_TAGS = ['script', 'style', 'iframe', 'object', 'embed', 'link', 'meta', 'form', 'base']
const DIRTY_ATTRS = new Set(['srcdoc', 'formaction', 'xlink:href'])

/**
 * Мягкая очистка HTML условия задачи (текст приходит с kompege.ru).
 * Убирает потенциально опасные теги, обработчики событий и javascript:-ссылки,
 * не трогая обычную разметку (абзацы, списки, таблицы, формулы, картинки).
 */
export function sanitizeHtml(html: string | null | undefined): string {
  if (!html) {
    return ''
  }
  if (typeof window === 'undefined') {
    return html
  }

  const doc = new DOMParser().parseFromString(`<div>${html}</div>`, 'text/html')
  const root = doc.body.firstElementChild
  if (!root) {
    return ''
  }

  for (const tag of FORBIDDEN_TAGS) {
    root.querySelectorAll(tag).forEach(el => el.remove())
  }

  root.querySelectorAll('*').forEach((el) => {
    for (const attr of Array.from(el.attributes)) {
      const name = attr.name.toLowerCase()
      const value = attr.value.trim().toLowerCase()
      const isJsUrl = (name === 'href' || name === 'src') && value.startsWith('javascript:')
      if (name.startsWith('on') || DIRTY_ATTRS.has(name) || isJsUrl) {
        el.removeAttribute(attr.name)
      }
    }
  })

  return root.innerHTML
}

/** Грубый текст из HTML для краткого превью (без тегов и лишних пробелов). */
export function htmlToPlainText(html: string | null | undefined): string {
  if (!html) {
    return ''
  }
  return html
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&[a-z]+;/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}
