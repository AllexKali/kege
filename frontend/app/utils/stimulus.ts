/** Минимальная форма условия (stimulus) — подходит и StimulusPreview, и ссылке из API. */
export interface StimulusLike {
  content?: string | null
  title?: string | null
  numbers?: string | null
}

/**
 * Показывать ли общее условие (stimulus) над текстом задания.
 *
 * Импорт КИМ с kompege.ru сохраняет в стимул текст задания 19 целиком —
 * тогда как у самого задания 19 этот же текст остаётся в `task.text`.
 * Без проверки ученик увидит условие дважды; у заданий 20 и 21 тексты
 * отличаются, и общее условие показывается.
 */
export function shouldShowStimulus(
  stimulus: StimulusLike | null | undefined,
  taskText: string | null | undefined
): boolean {
  if (!stimulus) return false
  const content = (stimulus.content ?? '').trim()
  // Условие без содержимого (только заголовок) — показываем как раньше.
  if (!content || !taskText) return true
  return content !== taskText.trim()
}

/**
 * Подпись номерной группы для бейджа.
 *
 * Приоритет: сохранённая в `stimulus.numbers` (ручная правка в банке),
 * иначе — вывод из состава участников. Если ничего нет — пустая строка
 * (отображение без бейджа).
 */
export function groupNumbersLabel(
  numbers: string | null | undefined,
  tasks: Array<{ exam_number?: number | null, number?: number | null }> = []
): string {
  const stored = numbers?.trim()
  if (stored) return stored
  const set = new Set<number>()
  for (const t of tasks) {
    const n = t.exam_number ?? t.number
    if (typeof n === 'number' && Number.isFinite(n) && n > 0) set.add(n)
  }
  if (set.size === 0) return ''
  const arr = [...set].sort((a, b) => a - b)
  const lo = arr[0]
  const hi = arr[arr.length - 1]
  if (lo === hi) return String(lo)
  return `${lo}–${hi}`
}

/** Подпись для селекта/списков: «№19–21», иначе заголовок условия. */
export function stimulusSelectLabel(
  stimulus: { numbers?: string | null, title?: string | null } | null | undefined,
  fallback: string = ''
): string {
  if (!stimulus) return fallback
  const n = stimulus.numbers?.trim()
  if (n) return `№${n}`
  const t = stimulus.title?.trim()
  if (t) return t
  return fallback
}
