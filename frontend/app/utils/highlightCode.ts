/**
 * Лёгкая подсветка кода: только реально используемые языки из highlight.js core.
 * Возвращает и HTML для блока кода, и токены с исходными смещениями — токены
 * нужны редактору/проверке, где важно сохранить выделение фрагментов.
 */
import hljs from 'highlight.js/lib/core'
import type { LanguageFn } from 'highlight.js'
import bash from 'highlight.js/lib/languages/bash'
import cpp from 'highlight.js/lib/languages/cpp'
import csharp from 'highlight.js/lib/languages/csharp'
import delphi from 'highlight.js/lib/languages/delphi'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import python from 'highlight.js/lib/languages/python'
import sql from 'highlight.js/lib/languages/sql'
import typescript from 'highlight.js/lib/languages/typescript'

const languages: Record<string, LanguageFn> = {
  bash,
  'c': cpp,
  cpp,
  'c++': cpp,
  csharp,
  'c#': csharp,
  'cs': csharp,
  delphi,
  java,
  javascript,
  'js': javascript,
  'pascal': delphi,
  python,
  'py': python,
  sql,
  typescript,
  'ts': typescript
}

for (const [name, language] of Object.entries(languages)) {
  if (!hljs.getLanguage(name)) {
    hljs.registerLanguage(name, language)
  }
}

export function resolveCodeLanguage(language?: string | null): string | null {
  const key = (language ?? '').trim().toLowerCase()
  return languages[key] ? key : null
}

/** HTML с подсвеченными токенами (highlight.js экранирует исходный код). */
export function highlightCode(code: string | null | undefined, language?: string | null): string {
  const source = code ?? ''
  const resolved = resolveCodeLanguage(language)
  return resolved
    ? hljs.highlight(source, { language: resolved, ignoreIllegals: true }).value
    : hljs.highlightAuto(source).value
}

export type CodeTokenKind = 'plain' | 'string' | 'keyword' | 'number' | 'comment' | 'function'

export interface CodeToken {
  text: string
  kind: CodeTokenKind
}

function tokenKind(className: string): CodeTokenKind {
  if (className.includes('hljs-string') || className.includes('hljs-attr') || className.includes('hljs-template-tag')) return 'string'
  if (className.includes('hljs-comment') || className.includes('hljs-quote')) return 'comment'
  if (className.includes('hljs-number') || className.includes('hljs-symbol')) return 'number'
  if (className.includes('hljs-title') || className.includes('hljs-function')) return 'function'
  if (className.includes('hljs-keyword') || className.includes('hljs-built_in') || className.includes('hljs-literal')) return 'keyword'
  return 'plain'
}

/** Простая эвристика для случаев, когда язык неизвестен или нет DOM. */
function fallbackTokens(value: string): CodeToken[] {
  const token = /(["'`])(?:\\.|(?!\1)[^\\\n])*\1|\/\/[^\n]*|\b(def|class|return|if|else|elif|for|while|in|import|from|as|try|except|finally|with|async|await|function|const|let|var|new|true|false|null|None|True|False)\b/g
  const result: CodeToken[] = []
  let last = 0
  for (const match of value.matchAll(token)) {
    const index = match.index ?? 0
    if (index > last) result.push({ text: value.slice(last, index), kind: 'plain' })
    const kind: CodeTokenKind = match[0].trimStart().startsWith('//')
      ? 'comment'
      : match[1] ? 'string' : 'keyword'
    result.push({ text: match[0], kind })
    last = index + match[0].length
  }
  if (last < value.length) result.push({ text: value.slice(last), kind: 'plain' })
  return result
}

/**
 * Токены с текстом исходного кода: длины и порядок совпадают с исходником,
 * поэтому их можно использовать внутри выделяемых фрагментов ответа.
 */
export function tokenizeCode(code: string | null | undefined, language?: string | null): CodeToken[] {
  const source = code ?? ''
  const resolved = resolveCodeLanguage(language)
  if (!resolved || typeof DOMParser === 'undefined') {
    return fallbackTokens(source)
  }

  const html = hljs.highlight(source, { language: resolved, ignoreIllegals: true }).value
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html')
  const tokens: CodeToken[] = []
  function append(text: string, kind: CodeTokenKind): void {
    if (!text) return
    const last = tokens[tokens.length - 1]
    if (last && last.kind === kind) last.text += text
    else tokens.push({ text, kind })
  }
  function walk(node: Node, inherited: CodeTokenKind): void {
    if (node.nodeType === 3) {
      append(node.nodeValue ?? '', inherited)
      return
    }
    if (node.nodeType !== 1) return
    const ownKind = tokenKind((node as HTMLElement).className)
    const kind = ownKind === 'plain' ? inherited : ownKind
    for (const child of Array.from(node.childNodes)) {
      walk(child, kind)
    }
  }
  for (const child of Array.from(doc.body.childNodes)) {
    walk(child, 'plain')
  }
  return tokens.some(token => token.text) ? tokens : fallbackTokens(source)
}
