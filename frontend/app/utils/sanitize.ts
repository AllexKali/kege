import katex from 'katex'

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

// Инлайновая \( … \) и блочная \[ … \] формулы.
const MATH_RE = /\\\(([\s\S]+?)\\\)|\\\[([\s\S]+?)\\\]/g

/** Мини-словарь LaTeX-команд для текстового превью (без полноценного рендера). */
const LATEX_COMMANDS: Record<string, string> = {
  times: '×',
  cdot: '·',
  div: '÷',
  pm: '±',
  leq: '≤',
  le: '≤',
  geq: '≥',
  ge: '≥',
  neq: '≠',
  ne: '≠',
  to: '→',
  rightarrow: '→',
  leftarrow: '←',
  infty: '∞',
  sqrt: '√',
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  log: 'log',
  lg: 'lg',
  ln: 'ln',
  mod: 'mod'
}

function renderTex(tex: string, displayMode: boolean, source: string): string {
  try {
    return katex.renderToString(tex, {
      displayMode,
      throwOnError: false,
      strict: 'ignore',
      trust: false
    })
  } catch {
    return source
  }
}

/**
 * Рендерит LaTeX-разметку (\( … \), \[ … \]) в HTML через KaTeX.
 * Обходит текстовые узлы, поэтому HTML-сущности (`&gt;`, `&amp;` и т.п.)
 * уже раскодированы — иначе KaTeX получил бы их как есть.
 */
export function renderMathHtml(html: string): string {
  if (!html || !html.includes('\\')) {
    return html
  }
  if (typeof window === 'undefined') {
    return html
  }

  const doc = new DOMParser().parseFromString(`<div>${html}</div>`, 'text/html')
  const root = doc.body.firstElementChild
  if (!root) {
    return html
  }

  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const textNodes: Text[] = []
  let current = walker.nextNode()
  while (current) {
    textNodes.push(current as Text)
    current = walker.nextNode()
  }

  for (const textNode of textNodes) {
    const value = textNode.nodeValue ?? ''
    if (!value.includes('\\(') && !value.includes('\\[')) {
      continue
    }

    const fragment = doc.createDocumentFragment()
    let lastIndex = 0
    MATH_RE.lastIndex = 0
    let match: RegExpExecArray | null
    while ((match = MATH_RE.exec(value)) !== null) {
      if (match.index > lastIndex) {
        fragment.appendChild(doc.createTextNode(value.slice(lastIndex, match.index)))
      }
      const displayMode = match[2] !== undefined
      const tex = (displayMode ? match[2] : match[1]) ?? ''
      const wrapper = doc.createElement('span')
      wrapper.innerHTML = renderTex(tex, displayMode, match[0])
      fragment.appendChild(wrapper)
      lastIndex = match.index + match[0].length
    }
    if (lastIndex < value.length) {
      fragment.appendChild(doc.createTextNode(value.slice(lastIndex)))
    }

    textNode.parentNode?.replaceChild(fragment, textNode)
  }

  return root.innerHTML
}

/**
 * Готовит условие задачи к выводу: очищает HTML от опасных тегов и
 * подставляет отрендеренные формулы (`\( … \)`, `\[ … \]`).
 */
export function renderTaskHtml(html: string | null | undefined): string {
  return renderMathHtml(sanitizeHtml(html))
}

/** Грубый текст из HTML для краткого превью (без тегов и лишних пробелов). */
export function htmlToPlainText(html: string | null | undefined): string {
  if (!html) {
    return ''
  }
  return html
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#0*39;/g, '\'')
    .replace(/&amp;/gi, '&')
    .replace(/&[a-z]+;/gi, ' ')
    .replace(/\\[()[\]]/g, ' ')
    .replace(/\\([a-zA-Z]+)/g, (match, cmd: string) => LATEX_COMMANDS[cmd] ?? match.replace('\\', ' '))
    .replace(/\s+/g, ' ')
    .trim()
}
