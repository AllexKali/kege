import type { MasteryConfidence, TaskMasteryNumber } from '~/types/api'

/** Подпись уровня доверия: сразу видно, где данных мало. */
export function confidenceLabel(confidence: MasteryConfidence): string {
  if (confidence === 'low') {
    return 'Мало данных'
  }
  if (confidence === 'medium') {
    return 'Средняя'
  }
  return 'Высокая'
}

/** Отклонение от базового уровня предмета в процентных пунктах. */
export function formatDelta(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return '—'
  }
  const rounded = Math.round(value * 10) / 10
  const sign = rounded > 0 ? '+' : rounded < 0 ? '−' : ''
  return `${sign}${Math.abs(rounded).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} п.п.`
}

/** Цвет ячейки тепловой карты по оценке владения номером. */
export function masteryCellClass(value: number | null): string {
  if (value == null) {
    return 'bg-slate-500/10 text-slate-500'
  }
  if (value < 40) {
    return 'bg-red-500/20 text-red-700 dark:text-red-300'
  }
  if (value < 60) {
    return 'bg-amber-500/20 text-amber-700 dark:text-amber-300'
  }
  if (value < 80) {
    return 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300'
  }
  return 'bg-emerald-500/30 text-emerald-800 dark:text-emerald-200'
}

/** Цвет отклонения: отрицательное — слабое место. */
export function deltaClass(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return 'text-slate-500'
  }
  if (value <= -10) {
    return 'text-red-600 dark:text-red-400'
  }
  if (value < 0) {
    return 'text-amber-600 dark:text-amber-400'
  }
  if (value >= 10) {
    return 'text-emerald-600 dark:text-emerald-400'
  }
  return 'text-slate-600 dark:text-slate-300'
}

type MasteryTotalsRow = Pick<TaskMasteryNumber, 'samples' | 'pending' | 'mastery_percent'>

/** Итоги по выбранным номерам: решения, ответы на проверке и средний mastery. */
export interface MasteryTotals {
  answers: number
  pending: number
  mastery: number | null
}

export function summarizeMastery(rows: MasteryTotalsRow[]): MasteryTotals {
  const answers = rows.reduce((sum, row) => sum + row.samples, 0)
  const pending = rows.reduce((sum, row) => sum + row.pending, 0)
  const mastery = rows.length
    ? rows.reduce((sum, row) => sum + row.mastery_percent, 0) / rows.length
    : null
  return { answers, pending, mastery }
}

type MasteryStatusRow = Pick<TaskMasteryNumber, 'correct' | 'partial' | 'incorrect' | 'pending'>

/** Доли статусов ответа в процентах; пустой набор даёт нули. */
export interface MasteryStatusShares {
  correct: number
  partial: number
  incorrect: number
  pending: number
}

export function statusShares(rows: MasteryStatusRow[]): MasteryStatusShares {
  const correct = rows.reduce((sum, row) => sum + row.correct, 0)
  const partial = rows.reduce((sum, row) => sum + row.partial, 0)
  const incorrect = rows.reduce((sum, row) => sum + row.incorrect, 0)
  const pending = rows.reduce((sum, row) => sum + row.pending, 0)
  const total = correct + partial + incorrect + pending
  const toPercent = (value: number) =>
    total > 0 ? Math.round((value / total) * 1000) / 10 : 0
  return {
    correct: toPercent(correct),
    partial: toPercent(partial),
    incorrect: toPercent(incorrect),
    pending: toPercent(pending)
  }
}
