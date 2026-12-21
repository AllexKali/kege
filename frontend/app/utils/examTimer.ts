import { parseUtc } from '~/utils/datetime'

export interface ExamEndInput {
  /** Крайний срок назначения (UTC-строка бэкенда). */
  deadline?: string | null
  /** Начало попытки (UTC-строка бэкенда). */
  startedAt?: string | null
  /** Длительность из назначения (минуты). Только явно заданное значение. */
  durationMinutes?: number | null
  /** Предмет варианта (оставлен для совместимости сигнатуры). */
  subject?: string | null
}

/**
 * Момент окончания попытки (мс) для таймера.
 *
 * * задана длительность — отсчёт от начала попытки, но не позже дедлайна;
 * * задан только дедлайн — дедлайн;
 * * нет ни того, ни другого — null (таймера нет, дедлайн не задан).
 */
export function examEndsAt(input: ExamEndInput): number | null {
  const deadline = parseUtc(input.deadline)?.getTime() ?? null
  const startedAt = parseUtc(input.startedAt)?.getTime() ?? null
  const hasExplicitDuration = input.durationMinutes != null && input.durationMinutes > 0

  let durationEnd: number | null = null
  if (hasExplicitDuration && startedAt != null) {
    durationEnd = startedAt + Number(input.durationMinutes) * 60_000
  }

  if (durationEnd != null && deadline != null) {
    return Math.min(deadline, durationEnd)
  }

  return durationEnd ?? deadline
}
