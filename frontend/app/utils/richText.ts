/**
 * HTML-текст из rich-редактора (TipTap/`UEditor`) и его текстовое видение.
 *
 * Тексты заданий и подполя Части 2 хранятся в HTML, но проверка, превью
 * `user_answer` и подсветка замечаний работают с обычным текстом: здесь
 * живут общие преобразования «HTML → текст» без DOM (работают и в тестах).
 */

/** Теги, которые создаёт редактор — по ним отличаем HTML от простого текста. */
const HTML_TAG_RE = /<\/?(?:p|div|br|h[1-6]|ul|ol|li|strong|b|em|i|u|s|strike|blockquote|pre|code|a|img|span|table|thead|tbody|tr|td|th|figure|figcaption|hr)(?=[\s/>])/i

/** Раскодирует HTML-сущности (порядок важен: `&amp;` — последней). */
function decodeEntities(text: string): string {
  return text
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#0*39;/g, '\'')
    .replace(/&#x0*27;/gi, '\'')
    .replace(/&amp;/gi, '&')
    .replace(/&[a-z]+;/gi, ' ')
}

/** Похожа ли строка на HTML-разметку rich-редактора. */
export function looksLikeHtml(value: string | null | undefined): boolean {
  return typeof value === 'string' && HTML_TAG_RE.test(value)
}

/** Экранирует спецсимволы HTML — для обычного текста в rich-редакторе. */
function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

/**
 * Преобразует обычный текст в HTML для rich-редактора: каждая строка
 * становится абзацем, пустые строки сохраняются. Нужно для старых
 * комментариев, сохранённых до перехода на TipTap.
 */
export function plainTextToHtml(value: string | null | undefined): string {
  if (!value) return ''
  if (looksLikeHtml(value)) return value
  return value
    .split(/\r?\n/)
    .map(line => line ? `<p>${escapeHtml(line)}</p>` : '<p></p>')
    .join('')
}

/**
 * Текст из HTML с сохранением абзацев: так проверка видит ответ ученика,
 * а замечания преподавателя работают по смещениям в этом же тексте.
 *
 * Обычный (не-HTML) текст возвращается как есть.
 */
export function richTextToText(html: string | null | undefined): string {
  if (!html) return ''
  if (!looksLikeHtml(html)) return html
  return decodeEntities(
    html
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<hr[^>]*>/gi, '\n')
      .replace(/<\/(?:p|div|h[1-6]|li|blockquote|pre|tr|figcaption)>/gi, '\n')
      .replace(/<[^>]*>/g, '')
  )
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

/**
 * Длина текста в символах без разметки — для счётчика и лимита длины.
 *
 * Границы абзацев не считаются (в отличие от `richTextToText`): так же
 * считает сам редактор при обрезке до `maxLength`.
 */
export function richTextCharCount(html: string | null | undefined): number {
  if (!html) return 0
  if (!looksLikeHtml(html)) return html.length
  return decodeEntities(
    html
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<[^>]*>/g, '')
  ).length
}
