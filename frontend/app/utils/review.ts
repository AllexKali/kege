import { extendedFields } from './answerWidgets'
import type { AnswerSpec } from './answerWidgets'
import { formatAnswerLines } from './answers'
import { looksLikeHtml, richTextToText } from './richText'
import type {
  ReviewAnnotation,
  ReviewCriterionScore,
  ReviewCriterionScorePayload,
  ReviewResult
} from '~/types/api'

/**
 * Чистая логика экрана проверки Части 2 (ТЗ, разделы 10.2–10.3).
 *
 * Здесь нет DOM и Vue: преобразование ответа ученика в текстовые поля для
 * выделения, шкалы баллов по критерию, подсветка фрагментов по замечаниям.
 * Модуль удобно покрывать тестами.
 */

export interface ReviewAnswerField {
  /** Подпись подполя ответа (ключ payload). */
  label: string
  /** Текст подполя для чтения и выделения фрагментов. */
  text: string
}

/** Типовые причины снятия баллов, если преподаватель не завёл свои. */
export const DEFAULT_REASONS: string[] = [
  'неточность в факте',
  'общее рассуждение вместо факта',
  'повтор факта из предыдущего аргумента',
  'не раскрыта причинно-следственная связь',
  'пример не подтверждает тезис',
  'лишний неверный элемент'
]

/** Заготовки причин: свои из рубрики, иначе список по умолчанию. */
export function availableReasons(typical?: string[] | null): string[] {
  const list = (typical ?? []).map(reason => reason.trim()).filter(Boolean)
  return list.length ? list : [...DEFAULT_REASONS]
}

/**
 * Возможные баллы критерия от 0 до максимума с шагом ``step``.
 * Всегда включает сам максимум (для дробных шагов).
 */
export function scoreOptions(maxPoints: number, step = 0.5): number[] {
  const safeMax = Math.max(0, Number(maxPoints) || 0)
  const options: number[] = []
  for (let value = 0; value <= safeMax + 1e-9; value += step) {
    options.push(Math.round(value * 100) / 100)
  }
  if (options.length === 0 || options[options.length - 1] !== safeMax) {
    options.push(safeMax)
  }
  return options
}

/** Сумма баллов по критериям (округление до сотых, чтобы не «плавала»). */
export function sumScores(scores: Array<{ points: number }>): number {
  const total = scores.reduce((acc, score) => acc + (Number(score.points) || 0), 0)
  return Math.round(total * 100) / 100
}

function flattenPlan(points: unknown[]): string[] {
  const lines: string[] = []
  for (const point of points) {
    if (point == null) continue
    if (typeof point !== 'object') {
      const raw = String(point)
      if (raw.trim()) lines.push(raw)
      continue
    }
    const node = point as { text?: unknown, children?: unknown }
    const text = typeof node.text === 'string' ? node.text : ''
    if (text.trim()) lines.push(text)
    if (Array.isArray(node.children)) {
      for (const child of flattenPlan(node.children)) {
        lines.push(`  ${child}`)
      }
    }
  }
  return lines
}

/** Превращает значение подполя ответа в читаемый текст. */
export function answerFieldText(value: unknown): string {
  if (value == null) return ''
  // Подполя с типом `text` хранят HTML rich-редактора — для выделения
  // замечаний нужен обычный текст (смещения считаются по нему же).
  if (typeof value === 'string') return looksLikeHtml(value) ? richTextToText(value) : value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  if (Array.isArray(value)) {
    if (value.length > 0 && typeof value[0] === 'object') {
      return flattenPlan(value).join('\n')
    }
    return value.map(item => String(item ?? '')).filter(item => item.trim()).join('\n')
  }
  if (typeof value === 'object') return flattenPlan([value]).join('\n')
  return String(value)
}

/** Цитата для backend: rich-text выделяется после очистки HTML. */
export function reviewQuote(rawValue: unknown, quote: string | null | undefined): string | null | undefined {
  return typeof rawValue === 'string' && looksLikeHtml(rawValue) ? null : quote
}

/**
 * Подполя ответа ученика для экрана проверки. Порядок берём из ``answer_spec``
 * задания; если его нет — по ключам сохранённого ответа.
 */
export function answerFields(
  spec: AnswerSpec | Record<string, unknown> | null | undefined,
  payload: Record<string, unknown> | null | undefined
): ReviewAnswerField[] {
  const source = payload ?? {}
  const labels = extendedFields((spec ?? {}) as AnswerSpec).map(field => field.label)
  const keys = labels.length ? labels : Object.keys(source)
  return keys.map(label => ({ label, text: answerFieldText(source[label]) }))
}

/**
 * Ответ для экрана проверки: у Части 1 это сохранённый краткий ответ, а не
 * структурированные подполя Части 2. Без этого fallback карточка показывала
 * только код/файл/вопрос и теряла сам ответ ученика.
 */
export function reviewAnswerFields(
  part: number,
  spec: AnswerSpec | Record<string, unknown> | null | undefined,
  payload: Record<string, unknown> | null | undefined,
  userAnswer: string | null | undefined
): ReviewAnswerField[] {
  if (part === 1) {
    return [{ label: 'Краткий ответ', text: formatAnswerLines(userAnswer) }]
  }
  return answerFields(spec, payload)
}

export interface HighlightSpan {
  id: string
  start: number
  end: number
}

export interface HighlightSegment {
  text: string
  /** ID замечаний, покрывающих фрагмент (может быть несколько). */
  ids: string[]
}

/**
 * Разбивает текст на сегменты по границам замечаний для подсветки.
 * Пересекающиеся фрагменты объединяются: сегмент может иметь несколько ``ids``.
 */
export function highlightSegments(text: string, spans: HighlightSpan[]): HighlightSegment[] {
  const length = text.length
  if (length === 0) return []

  const clean = spans
    .map(span => ({
      id: span.id,
      start: Math.max(0, Math.min(span.start, length)),
      end: Math.max(0, Math.min(span.end, length))
    }))
    .filter(span => Number.isFinite(span.start) && span.end > span.start)
  if (clean.length === 0) return [{ text, ids: [] }]

  const boundaries = new Set<number>([0, length])
  for (const span of clean) {
    boundaries.add(span.start)
    boundaries.add(span.end)
  }
  const points = [...boundaries].sort((a, b) => a - b)

  const segments: HighlightSegment[] = []
  for (let index = 0; index < points.length - 1; index += 1) {
    const start = points[index]!
    const end = points[index + 1]!
    const ids = clean
      .filter(span => span.start <= start && span.end >= end)
      .map(span => span.id)
    segments.push({ text: text.slice(start, end), ids })
  }
  return segments
}

/** Минимум полей критерия, нужный экрану проверки. */
export interface ReviewCriterionLike {
  id?: string | null
  code?: string | null
  title: string
  max_points: number
  /** checklist — отметки элементов и автоподсчёт по шкале; deduction — ввод баллов. */
  mode?: 'checklist' | 'deduction'
  elements?: { label: string, accepted?: string[] }[]
  /** Шкала «число верных элементов → баллы» (ключи — строки). */
  scale?: Record<string, number>
}

/**
 * Баллы критерия-checklist по числу отмеченных элементов.
 *
 * Берём наибольшее число верных элементов в шкале, не превышающее отмеченное
 * (шкала ``{3 → 2, 2 → 1, 0 → 0}`` даёт 2 за три элемента, 1 за два, 0 иначе).
 */
export function checklistScore(
  criterion: Pick<ReviewCriterionLike, 'scale'>,
  checkedCount: number
): number {
  const scale = criterion.scale ?? {}
  const keys = Object.keys(scale)
    .map(key => Number(key))
    .filter(key => Number.isFinite(key) && key <= checkedCount)
  if (!keys.length) {
    return 0
  }
  return Number(scale[String(Math.max(...keys))]) || 0
}

/** Находит сохранённые баллы критерия (id → код → название). */
function savedScore(
  criterion: ReviewCriterionLike,
  saved: ReviewCriterionScore[]
): ReviewCriterionScore | undefined {
  return saved.find(score =>
    (criterion.id && score.criterion_id === criterion.id)
    || (criterion.code && score.criterion_code === criterion.code)
    || (score.criterion_title && score.criterion_title === criterion.title)
  )
}

/**
 * Восстанавливает баллы по критериям из сохранённого черновика.
 * Сопоставление идёт по ``criterion_id``, затем по коду и названию: критерий
 * мог быть переименован или пересоздан при правке рубрики.
 */
export function initialCriterionPoints(
  criteria: ReviewCriterionLike[],
  review: ReviewResult | null | undefined
): number[] {
  const saved: ReviewCriterionScore[] = review?.criterion_scores ?? []
  return criteria.map(criterion => savedScore(criterion, saved)?.points ?? 0)
}

/**
 * Восстанавливает отметки элементов checklist из сохранённого черновика.
 * Возвращает массив (в порядке критериев) массивов индексов отмеченных
 * элементов; для критериев без режима checklist — пустые массивы.
 */
export function initialCheckedElements(
  criteria: ReviewCriterionLike[],
  review: ReviewResult | null | undefined
): number[][] {
  const saved: ReviewCriterionScore[] = review?.criterion_scores ?? []
  return criteria.map((criterion) => {
    if (criterion.mode !== 'checklist') {
      return []
    }
    return savedScore(criterion, saved)?.checked_elements ?? []
  })
}

/** Собирает баллы для сохранения: критерий рубрики + выставленный балл. */
export function criterionScoresPayload(
  criteria: ReviewCriterionLike[],
  points: number[],
  checked: number[][] = []
): ReviewCriterionScorePayload[] {
  return criteria.map((criterion, index) => ({
    criterion_id: criterion.id ?? null,
    criterion_code: criterion.code ?? null,
    criterion_title: criterion.title,
    max_points: criterion.max_points,
    points: points[index] ?? 0,
    checked_elements: criterion.mode === 'checklist' ? (checked[index] ?? []) : []
  }))
}

/** Замечания одного подполя ответа в виде диапазонов для подсветки. */
export function annotationSpans(
  annotations: ReviewAnnotation[],
  field: string,
  text?: string
): HighlightSpan[] {
  return annotations
    .filter((annotation) => {
      if (annotation.field !== field) return false
      if (!annotation.quote_stale) return true
      return text != null
        && annotation.start != null
        && annotation.end != null
        && annotation.start >= 0
        && annotation.end <= text.length
        && annotation.end > annotation.start
    })
    .map(annotation => ({
      id: annotation.id,
      start: annotation.start ?? -1,
      end: annotation.end ?? -1
    }))
}
