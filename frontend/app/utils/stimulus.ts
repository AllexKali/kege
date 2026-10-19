/** Минимальная форма условия (stimulus) — подходит и StimulusPreview, и ссылке из API. */
export interface StimulusLike {
  content?: string | null
  title?: string | null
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
