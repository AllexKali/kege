/**
 * Конструктор задания (Этап 3): чистая логика разметки ответа и проверки.
 *
 * Зеркалит схемы `answer_spec` и валидаторы из `app/schemas/answer_spec.py`
 * (ТЗ, раздел 16), чтобы преподаватель видел те же ошибки до отправки на backend.
 * Модуль не зависит от Vue — покрыт тестами (`tests/taskSpec.spec.ts`).
 */

import type { AnswerType } from './answerWidgets'

export type ScoringStrategy = 'exact' | 'positional' | 'set' | 'per_value'

/** Стратегии проверки — тот же реестр, что в `app/core/grading.py`. */
export const SCORING_STRATEGIES: ScoringStrategy[] = ['exact', 'positional', 'set', 'per_value']

/** Типы ответа с человекочитаемыми подписями и признаком автопроверки. */
export const ANSWER_TYPES: { value: AnswerType, label: string, auto: boolean }[] = [
  { value: 'text', label: 'Строка (информатика)', auto: true },
  { value: 'table', label: 'Таблица (информатика)', auto: true },
  { value: 'matching', label: 'Соответствие', auto: true },
  { value: 'gap_table', label: 'Таблица с пропусками', auto: true },
  { value: 'sequence_order', label: 'Последовательность', auto: true },
  { value: 'multi_select', label: 'Множественный выбор', auto: true },
  { value: 'short_text', label: 'Краткий текст', auto: true },
  { value: 'extended', label: 'Развёрнутый ответ (Часть 2)', auto: false }
]

export function taskAnswerTypeLabel(answerType: string): string {
  return ANSWER_TYPES.find(item => item.value === answerType)?.label ?? answerType
}

/** Типы, для которых ключ обязателён (как `KEY_REQUIRED_TYPES` на backend). */
const KEY_REQUIRED: ReadonlySet<string> = new Set([
  'text',
  'table',
  'matching',
  'gap_table',
  'sequence_order',
  'multi_select'
])

export function needsKey(answerType: string): boolean {
  return KEY_REQUIRED.has(answerType)
}

/** Автоматически проверяемый тип (есть стратегия) или ручная проверка. */
export function isAutoGraded(answerType: string): boolean {
  return ANSWER_TYPES.find(item => item.value === answerType)?.auto ?? false
}

// ---------------------------------------------------------------- значения по умолчанию

/** Разметка по умолчанию для типа ответа (заполняется по мере работы). */
export function defaultAnswerSpec(answerType: string): Record<string, unknown> | null {
  switch (answerType) {
    case 'matching':
      return { rows: ['А', 'Б'], options: ['1', '2', '3'], key: '', allow_repeats: false }
    case 'gap_table':
      return { cells: ['1', '2'], options: ['1', '2', '3'], key: '' }
    case 'sequence_order':
      return { items: ['А', 'Б', 'В'], key: '' }
    case 'multi_select':
      return { options: ['1', '2', '3'], key: '', reveal_count: false }
    case 'short_text':
      return { accepted: [], mode: 'lenient' }
    case 'extended':
      return { fields: [] }
    default:
      // text / table — без дополнительной разметки.
      return null
  }
}

/**
 * Стратегия по умолчанию для типа ответа (ТЗ, раздел 6.1). Для `extended`
 * стратегии нет — проверка вручную.
 */
export function defaultScoringStrategy(answerType: string): ScoringStrategy | null {
  switch (answerType) {
    case 'matching':
    case 'gap_table':
    case 'sequence_order':
    case 'text':
      return 'positional'
    case 'multi_select':
      return 'set'
    case 'short_text':
      return 'exact'
    case 'table':
      return 'per_value'
    default:
      return null
  }
}

/**
 * Конфигурация проверки по умолчанию. Для позиционных типов предлагаем таблицу
 * `errors → score` по самому частому образцу (0 ошибок = полный балл, 1 ошибка =
 * половина/единица), которую преподаватель уточняет в редакторе.
 */
export function defaultScoringConfig(answerType: string, maxScore?: number | null): Record<string, unknown> | null {
  const strategy = defaultScoringStrategy(answerType)
  if (!strategy) {
    return null
  }
  const config: Record<string, unknown> = { strategy }
  if (strategy === 'positional') {
    const max = maxScore && maxScore > 0 ? maxScore : 1
    const table: Record<string, number> = { 0: max }
    if (max >= 2) {
      table[1] = max - 1
    }
    config.errors_to_score = table
  }
  if (strategy === 'set') {
    config.substitution_partial = true
    config.partial_score = 1.0
  }
  if (strategy === 'exact' && answerType === 'short_text') {
    config.mode = 'lenient'
  }
  return config
}

// ---------------------------------------------------------------- валидация

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function asStringArray(value: unknown): string[] | null {
  if (!Array.isArray(value)) {
    return null
  }
  return value.map(item => String(item))
}

/**
 * Проверяет разметку по типу ответа. Возвращает список понятных ошибок
 * (пустой — всё в порядке). `None` допустим, кроме `extended`.
 */
export function validateAnswerSpec(answerType: string, spec: unknown): string[] {
  if (spec === null || spec === undefined) {
    if (answerType === 'extended') {
      return ['answer_spec: для развёрнутого ответа опишите подполя (fields)']
    }
    return []
  }
  if (!isObject(spec)) {
    return ['answer_spec: ожидается объект (JSON)']
  }

  // Неизвестный тип — всегда ошибка.
  if (!ANSWER_TYPES.some(item => item.value === answerType)) {
    return [`answer_spec: неизвестный тип ответа «${answerType}»`]
  }

  switch (answerType) {
    case 'matching': {
      const rows = asStringArray(spec.rows)
      const options = asStringArray(spec.options)
      if (!rows || rows.length === 0) return ['answer_spec.rows: нужны метки строк (А, Б, В…)']
      if (!options || options.length === 0) return ['answer_spec.options: нужен список вариантов']
      if (typeof spec.key !== 'string' || !spec.key.trim()) return ['answer_spec.key: строка цифр — правильная комбинация']
      return []
    }
    case 'gap_table': {
      const cells = asStringArray(spec.cells)
      const options = asStringArray(spec.options)
      if (!cells || cells.length === 0) return ['answer_spec.cells: нужны метки пропусков']
      if (!options || options.length === 0) return ['answer_spec.options: нужен общий перечень вариантов']
      if (typeof spec.key !== 'string' || !spec.key.trim()) return ['answer_spec.key: строка цифр — правильная комбинация']
      return []
    }
    case 'sequence_order': {
      const items = asStringArray(spec.items)
      if (!items || items.length === 0) return ['answer_spec.items: нужны элементы для упорядочивания']
      if (typeof spec.key !== 'string' || !spec.key.trim()) return ['answer_spec.key: правильный порядок (цифры)']
      return []
    }
    case 'multi_select': {
      const options = asStringArray(spec.options)
      if (!options || options.length === 0) return ['answer_spec.options: нужен список вариантов']
      if (typeof spec.key !== 'string' || !spec.key.trim()) return ['answer_spec.key: правильные варианты (строка цифр)']
      return []
    }
    case 'short_text': {
      const accepted = asStringArray(spec.accepted)
      if (!accepted || accepted.length === 0) return ['answer_spec.accepted: перечислите допустимые ответы']
      const mode = spec.mode
      if (mode !== undefined && mode !== 'strict' && mode !== 'lenient') {
        return ['answer_spec.mode: «strict» или «lenient»']
      }
      return []
    }
    case 'extended': {
      const fields = spec.fields
      if (!Array.isArray(fields) || fields.length === 0) {
        return ['answer_spec.fields: опишите подполя развёрнутого ответа']
      }
      for (let index = 0; index < fields.length; index += 1) {
        const field = fields[index]
        if (!isObject(field) || typeof field.label !== 'string' || !field.label.trim()) {
          return [`answer_spec.fields[${index}]: нужна подпись подполя`]
        }
      }
      return []
    }
    default:
      // text / table — без разметки.
      return []
  }
}

/** Проверяет `scoring_config`: стратегия задана и есть в реестре. */
export function validateScoringConfig(config: unknown): string[] {
  if (config === null || config === undefined) {
    return []
  }
  if (!isObject(config)) {
    return ['scoring_config: ожидается объект (JSON)']
  }
  const strategy = config.strategy
  if (!strategy) {
    return ['scoring_config.strategy: укажите стратегию проверки']
  }
  if (!SCORING_STRATEGIES.includes(strategy as ScoringStrategy)) {
    return [
      `scoring_config.strategy: неизвестная стратегия «${strategy}». Доступны: ${SCORING_STRATEGIES.join(', ')}`
    ]
  }
  return []
}

/** Совокупная проверка разметки и правил задания (как `validate_task_config`). */
export function validateTaskSpec(input: {
  answer_type: string
  answer_spec?: unknown
  scoring_config?: unknown
  key?: string
}): string[] {
  const errors = validateAnswerSpec(input.answer_type, input.answer_spec ?? null)
  errors.push(...validateScoringConfig(input.scoring_config ?? null))
  if (needsKey(input.answer_type) && !(input.key ?? '').trim()) {
    errors.push('key: для автоматической проверки задайте правильный ответ')
  }
  return errors
}
