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
