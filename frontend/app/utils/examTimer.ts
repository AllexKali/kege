import { parseUtc } from '~/utils/datetime'

/**
 * Длительность экзамена по предмету (минуты) — запасное значение, если
 * преподаватель не задал длительность в назначении и не указал крайний срок.
 */
export const EXAM_DURATION_BY_SUBJECT: Record<string, number> = {
  informatics: 235,
  history: 180,
  social_studies: 210
}

export const DEFAULT_EXAM_DURATION_MINUTES = 235

export function subjectDurationMinutes(subject?: string | null): number {
  if (subject && EXAM_DURATION_BY_SUBJECT[subject] != null) {
    return EXAM_DURATION_BY_SUBJECT[subject]!
  }
  return DEFAULT_EXAM_DURATION_MINUTES
}

export interface ExamEndInput {
  /** Крайний срок назначения (UTC-строка бэкенда). */
  deadline?: string | null
  /** Начало попытки (UTC-строка бэкенда). */
  startedAt?: string | null
  /** Длительность из назначения; null/undefined — по предмету. */
  durationMinutes?: number | null
  /** Предмет варианта — для длительности по умолчанию. */
  subject?: string | null
}

/**
 * Момент окончания экзамена (мс) для таймера.
 *
 * * задана длительность — отсчёт от начала попытки, но не позже дедлайна;
 * * задан только дедлайн — дедлайн (прежнее поведение);
 * * нет ни того, ни другого — длительность предмета от начала попытки.
 */
export function examEndsAt(input: ExamEndInput): number | null {
  const deadline = parseUtc(input.deadline)?.getTime() ?? null
  const startedAt = parseUtc(input.startedAt)?.getTime() ?? null
  const hasExplicitDuration = input.durationMinutes != null && input.durationMinutes > 0

  let durationEnd: number | null = null
  if (startedAt != null) {
    const minutes = hasExplicitDuration
      ? Number(input.durationMinutes)
      : subjectDurationMinutes(input.subject)
    durationEnd = startedAt + minutes * 60_000
  }

  if (hasExplicitDuration) {
    if (deadline != null && durationEnd != null) {
      return Math.min(deadline, durationEnd)
    }
    return deadline ?? durationEnd
  }

  return deadline ?? durationEnd
}
