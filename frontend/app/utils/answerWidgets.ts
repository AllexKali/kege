/**
 * Виджеты Части 1 (ТЗ, раздел 5): чистая логика кодирования ответа.
 *
 * Ответ ученика backend хранит одной строкой (`StudentAnswer.user_answer`).
 * Виджет показывает разметку из `answer_spec` задания, а наружу отдаёт строку,
 * которую сравнивает стратегия проверки (`app/core/grading.py`):
 *
 * * `matching` / `gap_table` / `sequence_order` — цифры «позиция в позицию»;
 * * `multi_select` — множество цифр (порядок не важен);
 * * `short_text` — обычный текст;
 * * `text` / `table` — легаси-ввод информатики.
 *
 * Здесь нет DOM и Vue: только функции, поэтому модуль удобно покрывать тестами.
 */

import { looksLikeHtml, richTextToText } from './richText'

/** Типы ответа из реестра `answer_spec` (ядро выбирает поведение по имени). */
export type AnswerType
  = | 'text'
    | 'table'
    | 'matching'
    | 'gap_table'
    | 'sequence_order'
    | 'multi_select'
    | 'short_text'
    | 'extended'

export interface MatchingSpec {
  rows: string[]
  options: string[]
  key?: string
  allow_repeats?: boolean
}

export interface GapTableSpec {
  cells: string[]
  options: string[]
  key?: string
}

export interface SequenceOrderSpec {
  items: string[]
  key?: string
}

export interface MultiSelectSpec {
  options: string[]
  key?: string
  reveal_count?: boolean
}

export interface ShortTextSpec {
  accepted?: string[]
  mode?: 'strict' | 'lenient'
}

export interface ExtendedField {
  label: string
  type?: 'text' | 'list' | 'tree'
  max_length?: number | null
}

export interface ExtendedSpec {
  fields?: ExtendedField[]
}

/** Подпункт сложного плана (Часть 2, обществознание, №24). */
export interface PlanSubPoint {
  text: string
}

/** Пункт сложного плана с подпунктами. */
export interface PlanPoint {
  text: string
  children: PlanSubPoint[]
}

/**
 * Значение одного подполя развёрнутого ответа:
 * текст, список текстов или пункты сложного плана.
 */
export type ExtendedFieldValue = string | string[] | PlanPoint[]

/** Структурированный ответ Части 2: подпись подполя → значение. */
export type ExtendedAnswer = Record<string, ExtendedFieldValue>

export type AnswerSpec
  = | MatchingSpec
    | GapTableSpec
    | SequenceOrderSpec
    | MultiSelectSpec
    | ShortTextSpec
    | ExtendedSpec
    | null
    | undefined

/** Человекочитаемые названия типов ответа. */
const ANSWER_TYPE_LABELS: Record<string, string> = {
  text: 'Ввод строки',
  table: 'Таблица',
  matching: 'Соответствие',
  gap_table: 'Таблица с пропусками',
  sequence_order: 'Последовательность',
  multi_select: 'Множественный выбор',
  short_text: 'Краткий текст',
  extended: 'Развёрнутый ответ'
}

export function answerTypeLabel(answerType: string): string {
  return ANSWER_TYPE_LABELS[answerType] ?? answerType
}

/** Ответы «позиция в позицию» — строка цифр, длина важна. */
export function isPositionalType(answerType: string): boolean {
  return answerType === 'matching' || answerType === 'gap_table' || answerType === 'sequence_order'
}

export function isMultiSelectType(answerType: string): boolean {
  return answerType === 'multi_select'
}

/** Тип вводится текстом (легаси-информатика и краткий ответ). */
export function isTextType(answerType: string): boolean {
  return answerType === 'text' || answerType === 'table' || answerType === 'short_text'
}

/** Число «слотов» ответа (строк / пропусков / элементов) по разметке. */
export function answerSlotCount(answerType: string, spec: AnswerSpec): number {
  const s = (spec ?? {}) as Record<string, unknown>
  if (answerType === 'matching') return Array.isArray(s.rows) ? s.rows.length : 0
  if (answerType === 'gap_table') return Array.isArray(s.cells) ? s.cells.length : 0
  if (answerType === 'sequence_order') return Array.isArray(s.items) ? s.items.length : 0
  return 0
}

/** Убирает разделители и пробелы — так же, как `normalize_digits` на backend. */
export function normalizeDigits(value: string | null | undefined): string {
  return String(value ?? '').replace(/[\s,;.:-]+/g, '')
}

/** Разбирает строку ответа в список цифр (по одной на слот). */
export function splitDigits(value: string | null | undefined): string[] {
  return normalizeDigits(value).split('').filter(Boolean)
}

/**
 * Раскладывает ответ по слотам фиксированной длины. Пустые слоты — `''`,
 * лишние символы отбрасываются, недостающие дополняются пустыми.
 */
export function slotValues(value: string | null | undefined, slots: number): string[] {
  const digits = splitDigits(value)
  const result: string[] = []
  for (let index = 0; index < Math.max(slots, 0); index += 1) {
    result.push(digits[index] ?? '')
  }
  return result
}

/** Собирает слоты в строку ответа (пустые слоты не попадают в строку). */
export function joinDigits(values: Array<string | number | null | undefined>): string {
  return values
    .map(item => String(item ?? '').trim())
    .filter(Boolean)
    .join('')
}

// ---------------------------------------------------- множественный выбор

/** Добавляет/убирает цифру в ответе (порядок не важен, дубликаты убраны). */
export function toggleDigit(current: string | null | undefined, digit: string): string {
  const chosen = new Set(splitDigits(current))
  const key = String(digit)
  if (chosen.has(key)) {
    chosen.delete(key)
  } else {
    chosen.add(key)
  }
  return [...chosen].sort().join('')
}

export function isDigitChosen(current: string | null | undefined, digit: string): boolean {
  return splitDigits(current).includes(String(digit))
}

// ---------------------------------------------------- перестановка

/** Меняет местами два элемента массива (перестановка последовательности). */
export function moveItem<T>(items: readonly T[], from: number, to: number): T[] {
  const copy = [...items]
  if (from < 0 || from >= copy.length || to < 0 || to >= copy.length || from === to) {
    return copy
  }
  const [moved] = copy.splice(from, 1)
  if (moved === undefined) {
    return copy
  }
  copy.splice(to, 0, moved)
  return copy
}

// ---------------------------------------------------- чтение разметки

export function specOptions(spec: AnswerSpec): string[] {
  const s = (spec ?? {}) as Record<string, unknown>
  return Array.isArray(s.options) ? (s.options as string[]) : []
}

export function specRows(spec: AnswerSpec): string[] {
  const s = (spec ?? {}) as Record<string, unknown>
  if (Array.isArray(s.rows)) return s.rows as string[]
  if (Array.isArray(s.cells)) return s.cells as string[]
  return []
}

export function specItems(spec: AnswerSpec): string[] {
  const s = (spec ?? {}) as Record<string, unknown>
  return Array.isArray(s.items) ? (s.items as string[]) : []
}

/**
 * Проверяет, можно ли считать ответ полным: все слоты заполнены.
 * Для текстовых типов — непустая строка.
 */
export function isAnswerComplete(
  answerType: string,
  spec: AnswerSpec,
  value: string | null | undefined
): boolean {
  if (isPositionalType(answerType)) {
    const slots = answerSlotCount(answerType, spec)
    if (slots === 0) return false
    return slotValues(value, slots).every(item => item !== '')
  }
  if (isMultiSelectType(answerType)) {
    return splitDigits(value).length > 0
  }
  return String(value ?? '').trim().length > 0
}

// ---------------------------------------------------- развёрнутый ответ (Часть 2)

/** Подполя разметки развёрнутого ответа (пустой список, если их нет). */
export function extendedFields(spec: AnswerSpec): ExtendedField[] {
  const s = (spec ?? {}) as Record<string, unknown>
  if (!Array.isArray(s.fields)) {
    return []
  }
  return (s.fields as unknown[])
    .filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === 'object')
    .map(item => ({
      label: String(item.label ?? ''),
      type: (item.type === 'list' || item.type === 'tree' ? item.type : 'text') as ExtendedField['type'],
      max_length: typeof item.max_length === 'number' ? item.max_length : null
    }))
    .filter(field => field.label !== '')
}

/** Пустой структурированный ответ по разметке: значения — по типу подполя. */
export function emptyExtendedAnswer(spec: AnswerSpec): ExtendedAnswer {
  const answer: ExtendedAnswer = {}
  for (const field of extendedFields(spec)) {
    answer[field.label] = field.type === 'text' ? '' : []
  }
  return answer
}

/** Приводит произвольный объект к форме разметки (для восстановления черновика). */
export function normalizeExtendedAnswer(spec: AnswerSpec, value: unknown): ExtendedAnswer {
  const source = (value && typeof value === 'object' ? value : {}) as Record<string, unknown>
  const answer: ExtendedAnswer = {}
  for (const field of extendedFields(spec)) {
    const raw = source[field.label]
    if (field.type === 'text') {
      answer[field.label] = typeof raw === 'string' ? raw : ''
    } else if (field.type === 'tree') {
      answer[field.label] = Array.isArray(raw) ? (raw as PlanPoint[]) : []
    } else {
      answer[field.label] = Array.isArray(raw) ? (raw as string[]).map(item => String(item)) : []
    }
  }
  return answer
}

function isEmptyFieldValue(value: ExtendedFieldValue | undefined): boolean {
  if (value == null) {
    return true
  }
  if (typeof value === 'string') {
    // Текст rich-редактора — пуст и `<p></p>` (или `<p><br></p>`).
    return (looksLikeHtml(value) ? richTextToText(value) : value).trim() === ''
  }
  if (Array.isArray(value)) {
    if (value.length === 0) {
      return true
    }
    // Массив строк (список) либо массив пунктов плана.
    return value.every((item) => {
      if (typeof item === 'string') {
        return item.trim() === ''
      }
      if (item && typeof item === 'object') {
        const point = item as PlanPoint
        return (point.text ?? '').trim() === '' && (point.children ?? []).length === 0
      }
      return true
    })
  }
  return false
}

/** Пуст ли развёрнутый ответ (все подполя не заполнены). */
export function isExtendedAnswerEmpty(answer: Record<string, unknown> | null | undefined): boolean {
  const source = answer ?? {}
  const keys = Object.keys(source)
  if (keys.length === 0) {
    return true
  }
  return keys.every(key => isEmptyFieldValue(source[key] as ExtendedFieldValue | undefined))
}

/** Сложный план в читаемый многострочный текст (для предпросмотра ответа). */
function planPreview(points: PlanPoint[]): string {
  return points
    .filter(point => (point.text ?? '').trim() !== '' || (point.children ?? []).length > 0)
    .map((point, index) => {
      const head = `${index + 1}. ${(point.text ?? '').trim()}`
      const subs = (point.children ?? [])
        .map(child => (child.text ?? '').trim())
        .filter(Boolean)
        .map(child => `   - ${child}`)
      return [head, ...subs].join('\n')
    })
    .join('\n')
}

/**
 * Текстовый предпросмотр развёрнутого ответа: он же уходит в `user_answer`
 * (backend хранит превью отдельно, полный ответ — в `payload`).
 */
export function extendedAnswerPreview(answer: Record<string, unknown> | null | undefined): string {
  const source = answer ?? {}
  return Object.entries(source)
    .map(([label, value]) => {
      if (typeof value === 'string') {
        const text = (looksLikeHtml(value) ? richTextToText(value) : value).trim()
        return text ? `${label}: ${text}` : ''
      }
      if (Array.isArray(value) && value.length && typeof value[0] === 'object') {
        const plan = planPreview(value as PlanPoint[])
        return plan ? `${label}:\n${plan}` : ''
      }
      const list = ((value as string[] | undefined) ?? [])
        .map(item => String(item).trim())
        .filter(Boolean)
      return list.length ? `${label}: ${list.join('; ')}` : ''
    })
    .filter(Boolean)
    .join('\n')
}

/** Требуется ли для развёрнутого ответа план (счётчики самопроверки). */
export function planCounts(points: PlanPoint[] | null | undefined): { points: number, subpoints: number } {
  const list = points ?? []
  return {
    points: list.filter(point => (point.text ?? '').trim() !== '').length,
    subpoints: list.reduce(
      (total, point) => total + (point.children ?? []).filter(child => (child.text ?? '').trim() !== '').length,
      0
    )
  }
}
