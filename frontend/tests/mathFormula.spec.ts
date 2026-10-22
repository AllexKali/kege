// Тесты формул в rich-редакторе (`app/utils/mathFormula.ts`).
//
// Формулы хранятся как LaTeX в делимитерах (`\( … \)` / `\[ … \]`), а в
// TinyMCE показываются отрендеренными блоками KaTeX. Здесь проверяем, что
// прямой и обратный переход не теряет LaTeX и не оставляет KaTeX-разметку
// в сохраняемом HTML.
import { describe, expect, it } from 'vitest'

import {
  buildFormulaElement,
  containsLatex,
  MATH_FORMULA_SELECTOR,
  readFormula,
  renderFormulasForEditor,
  restoreFormulasFromEditor
} from '../app/utils/mathFormula'

describe('mathFormula', () => {
  it('видит LaTeX только в делимитерах', () => {
    expect(containsLatex('Формула \\(x^2\\)')).toBe(true)
    expect(containsLatex('Блочная \\[x^2\\]')).toBe(true)
    expect(containsLatex('Просто текст и \\frac{1}{2}')).toBe(false)
    expect(containsLatex('')).toBe(false)
    expect(containsLatex(null)).toBe(false)
  })

  it('рендерит строчную формулу в нередактируемый блок KaTeX', () => {
    const html = renderFormulasForEditor('<p>При x = \\(\\frac{1}{2}\\) ответ</p>')

    expect(html).not.toContain('\\(')
    expect(html).toContain('math-formula')
    expect(html).toContain('contenteditable="false"')
    expect(html).toContain('data-latex="\\frac{1}{2}"')
    expect(html).toContain('class="katex"')

    const doc = new DOMParser().parseFromString(html, 'text/html')
    const formula = doc.querySelector(MATH_FORMULA_SELECTOR)
    expect(formula).not.toBeNull()
    expect(readFormula(formula!)).toEqual({ latex: '\\frac{1}{2}', display: false })
  })

  it('рендерит блочную формулу и помечает режим', () => {
    const html = renderFormulasForEditor('<p>\\[\\sqrt{2}\\]</p>')
    const doc = new DOMParser().parseFromString(html, 'text/html')
    const formula = doc.querySelector(MATH_FORMULA_SELECTOR)

    expect(formula?.getAttribute('data-display')).toBe('block')
    expect(readFormula(formula!).display).toBe(true)
    // KaTeX-разметка длинного радикала использует SVG — он должен выжить.
    expect(html).toContain('<svg')
  })

  it('возвращает исходный LaTeX при сохранении', () => {
    const source = '<p>При x = \\(\\frac{1}{2}\\) и \\[x^2 + y^2\\] ответ</p>'
    const editorHtml = renderFormulasForEditor(source)

    expect(restoreFormulasFromEditor(editorHtml)).toBe(source)
  })

  it('не портит HTML-сущности и специальные символы в формулах', () => {
    const source = '<p>\\(a &lt; b &amp; c\\)</p>'

    expect(restoreFormulasFromEditor(renderFormulasForEditor(source))).toBe(source)
  })

  it('оставляет текст без формул как есть', () => {
    const html = '<p>Просто <strong>текст</strong> без формул</p>'
    expect(renderFormulasForEditor(html)).toBe(html)
    expect(restoreFormulasFromEditor(html)).toBe(html)
  })

  it('не падает на некорректном LaTeX и сохраняет исходную строку', () => {
    const html = renderFormulasForEditor('<p>\\(\\frac{1}{\\)</p>')

    expect(html).toContain('math-formula')
    expect(restoreFormulasFromEditor(html)).toBe('<p>\\(\\frac{1}{\\)</p>')
  })

  it('создаёт элемент формулы с нужными атрибутами', () => {
    const element = buildFormulaElement(document, 'x^2', true)

    expect(element.tagName).toBe('SPAN')
    expect(element.className).toBe('math-formula')
    expect(element.getAttribute('contenteditable')).toBe('false')
    expect(element.innerHTML).toContain('katex')
  })
})
