import katex from 'katex'

/**
 * Формулы в rich-тексте хранятся как обычный LaTeX в делимитерах:
 * `\( … \)` — строчная, `\[ … \]` — блочная. Такой формат уже понимает
 * вывод (`renderTaskHtml` в `utils/sanitize.ts`), поэтому в БД и в API
 * ничего не меняется, а старые задания продолжают отображаться.
 *
 * В редакторе TinyMCE формулу удобнее видеть отрендеренной. Для этого
 * делимитеры временно превращаются в нередактируемый `<span>` с готовой
 * KaTeX-разметкой (`renderFormulasForEditor`), а перед сохранением
 * превращаются обратно в текст (`restoreFormulasFromEditor`). В хранимый
 * HTML KaTeX-разметка не попадает.
 */

/** CSS-класс нередактируемого блока формулы в теле редактора. */
export const MATH_FORMULA_CLASS = 'math-formula'

/** Селектор блока формулы (в теле редактора и в тестах). */
export const MATH_FORMULA_SELECTOR = `span.${MATH_FORMULA_CLASS}[data-latex]`

/** Инлайновая \( … \) и блочная \[ … \] формулы. */
const MATH_RE = /\\\(([\s\S]+?)\\\)|\\\[([\s\S]+?)\\\]/g

export interface MathFormulaValue {
  latex: string
  display: boolean
}

/** Рендерит LaTeX в HTML через KaTeX (только HTML-часть, без MathML). */
function katexToHtml(latex: string, display: boolean): string {
  return katex.renderToString(latex, {
    displayMode: display,
    throwOnError: false,
    strict: 'ignore',
    trust: false,
    // MathML не нужен: TinyMCE вырезает теги `<math>` из содержимого.
    output: 'html'
  })
}

/**
 * Создаёт нередактируемый элемент формулы для тела TinyMCE.
 * `data-latex` хранит исходный LaTeX — по нему формула открывается
 * в диалоге редактирования и восстанавливается при сохранении.
 */
export function buildFormulaElement(doc: Document, latex: string, display: boolean): HTMLSpanElement {
  const span = doc.createElement('span')
  span.className = MATH_FORMULA_CLASS
  span.setAttribute('data-latex', latex)
  span.setAttribute('data-display', display ? 'block' : 'inline')
  // Без плагина noneditable (он премиальный) запрещаем правку внутренностей
  // штатным атрибутом HTML: браузер делает элемент атомарным.
  span.setAttribute('contenteditable', 'false')
  span.innerHTML = katexToHtml(latex, display)
  return span
}

/** Читает LaTeX и режим из элемента формулы. */
export function readFormula(element: Element): MathFormulaValue {
  return {
    latex: element.getAttribute('data-latex') ?? '',
    display: element.getAttribute('data-display') === 'block'
  }
}

/** Есть ли в HTML хотя бы одна формула в делимитерах. */
export function containsLatex(html: string | null | undefined): boolean {
  if (!html || !html.includes('\\')) {
    return false
  }
  MATH_RE.lastIndex = 0
  const found = MATH_RE.test(html)
  MATH_RE.lastIndex = 0
  return found
}

/**
 * Подготавливает HTML для TinyMCE: превращает `\( … \)` / `\[ … \]`
 * в отрендеренные нередактируемые формулы.
 */
export function renderFormulasForEditor(html: string | null | undefined): string {
  const source = html ?? ''
  if (!containsLatex(source) || typeof DOMParser === 'undefined') {
    return source
  }

  const doc = new DOMParser().parseFromString(`<body>${source}</body>`, 'text/html')
  const walker = doc.createTreeWalker(doc.body, NodeFilter.SHOW_TEXT)
  const textNodes: Text[] = []
  let node = walker.nextNode()
  while (node) {
    textNodes.push(node as Text)
    node = walker.nextNode()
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
      const display = match[2] !== undefined
      const latex = (display ? match[2] : match[1]) ?? ''
      fragment.appendChild(buildFormulaElement(doc, latex, display))
      lastIndex = match.index + match[0].length
    }
    if (lastIndex < value.length) {
      fragment.appendChild(doc.createTextNode(value.slice(lastIndex)))
    }

    textNode.parentNode?.replaceChild(fragment, textNode)
  }

  return doc.body.innerHTML
}

/**
 * Обратная операция: заменяет отрендеренные формулы на исходные
 * делимитеры, чтобы в модель и БД попадал только LaTeX.
 */
export function restoreFormulasFromEditor(html: string | null | undefined): string {
  const source = html ?? ''
  if (!source.includes('data-latex') || typeof DOMParser === 'undefined') {
    return source
  }

  const doc = new DOMParser().parseFromString(`<body>${source}</body>`, 'text/html')
  const formulas = Array.from(doc.querySelectorAll(MATH_FORMULA_SELECTOR))
  for (const formula of formulas) {
    const { latex, display } = readFormula(formula)
    formula.replaceWith(doc.createTextNode(display ? `\\[${latex}\\]` : `\\(${latex}\\)`))
  }

  return doc.body.innerHTML
}
