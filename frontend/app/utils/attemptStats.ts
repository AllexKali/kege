import type { AssignmentMode } from '~/types/api'

/**
 * Mode-aware представление попыток в UI (решение 15.12.2026).
 *
 * - `finished` — физически завершённая попытка (`finished_at` есть);
 * - `trainer_draft` — сохранённый черновик тренажёра: `is_finished=false`,
 *   `is_draft=true`, `stat_eligible=true` — полноценное тренировочное наблюдение;
 * - `live_only` — незавершённая `exam`/`simulation`: показывается в live-потоке,
 *   но не входит в итоговые/оценочные метрики (`stat_eligible=false`);
 * - `none` — попытки нет.
 */
export type AttemptStatKind = 'finished' | 'trainer_draft' | 'live_only' | 'none'

export interface AttemptFlagFields {
  mode?: AssignmentMode | string | null
  finished?: boolean
  is_finished?: boolean
  is_draft?: boolean
  is_live_only?: boolean
  stat_eligible?: boolean
  status?: string | null
}

export const ATTEMPT_STATUS_LABELS: Record<AttemptStatKind, string> = {
  finished: 'Завершена',
  trainer_draft: 'Черновик тренажёра',
  live_only: 'Новая попытка, не в зачёте',
  none: 'Нет попытки'
}

export const ATTEMPT_STATUS_TITLES: Record<AttemptStatKind, string> = {
  finished: 'Попытка физически завершена (finished_at заполнен)',
  trainer_draft: 'Черновик тренажёра учтён в статистике как тренировочное наблюдение, хотя попытка не завершена',
  live_only: 'Незавершённая проверочная — не учитывается в статистике',
  none: 'Сохранённой попытки нет'
}

export function isTrainerMode(mode: AssignmentMode | string | null | undefined): boolean {
  return (mode ?? 'exam') === 'trainer'
}

export function assignmentModeLabel(mode: AssignmentMode | string | null | undefined): string {
  if (mode === 'trainer') return 'Тренажёр'
  if (mode === 'simulation') return 'Станция КЕГЭ'
  if (mode === 'exam') return 'Проверочная'
  return mode ?? '—'
}

export function attemptStatKind(fields: AttemptFlagFields): AttemptStatKind {
  const finished = fields.is_finished ?? fields.finished ?? false
  if (finished) {
    return 'finished'
  }
  if (fields.status === 'not_started') {
    return 'none'
  }
  const eligible = fields.stat_eligible ?? isTrainerMode(fields.mode)
  if (fields.is_live_only) {
    return 'live_only'
  }
  if (fields.is_draft || fields.status === 'in_progress') {
    return eligible ? 'trainer_draft' : 'live_only'
  }
  if (fields.stat_eligible && !finished) {
    return eligible ? 'trainer_draft' : 'live_only'
  }
  return 'none'
}

export function attemptStatusLabel(fields: AttemptFlagFields): string {
  return ATTEMPT_STATUS_LABELS[attemptStatKind(fields)]
}

export function attemptStatusTitle(fields: AttemptFlagFields): string {
  return ATTEMPT_STATUS_TITLES[attemptStatKind(fields)]
}

export function attemptStatusColor(
  fields: AttemptFlagFields
): 'success' | 'info' | 'neutral' | 'warning' {
  const kind = attemptStatKind(fields)
  if (kind === 'finished') return 'success'
  if (kind === 'trainer_draft') return 'info'
  if (kind === 'live_only') return 'warning'
  return 'neutral'
}

/** Длительность есть только у физически завершённых попыток. */
export function attemptDurationMinutes(
  value: number | null | undefined,
  finished: boolean | undefined
): number | null {
  return finished ? (value ?? null) : null
}

export interface JournalResultLike extends AttemptFlagFields {
  score?: number | null
}

export interface JournalResultPresentation {
  label: string
  color: 'success' | 'info' | 'warning' | 'neutral'
  title: string
  includeScore: boolean
}

/** Подпись результата в журнале ученика/снимке отчёта. */
export function presentJournalResult(result: JournalResultLike): JournalResultPresentation {
  const kind = attemptStatKind(result)
  const score = result.score ?? null
  if (kind === 'trainer_draft') {
    return {
      label: `Черновик тренажёра · ${score ?? '—'} (перв.)`,
      color: 'info',
      title: 'Черновик тренажёра учтён в статистике; попытка не завершена (is_finished=false)',
      includeScore: true
    }
  }
  if (kind === 'live_only') {
    return {
      label: 'Новая попытка, не в зачёте',
      color: 'warning',
      title: 'Незавершённая проверочная — не учитывается в статистике',
      includeScore: false
    }
  }
  if (kind === 'finished') {
    return {
      label: `${score ?? '—'} (перв.)`,
      color: 'success',
      title: 'Попытка завершена',
      includeScore: true
    }
  }
  if (result.status === 'not_started') {
    return {
      label: 'Не начато',
      color: 'neutral',
      title: 'Попытка не начата',
      includeScore: false
    }
  }
  return {
    label: 'Не завершён',
    color: 'neutral',
    title: 'Попытка не завершена',
    includeScore: false
  }
}

export interface AttemptDurationFields extends AttemptFlagFields {
  execution_time_minutes?: number | null
}

/**
 * Средняя длительность stat-eligible завершённых попыток.
 *
 * Учитываются все физически завершённые stat-eligible попытки, даже без
 * оценённого балла (pending/no-grade): длительность от балла не зависит.
 * Черновики тренажёра и live-only контроль длительности не дают.
 */
export function averageStatEligibleFinishedDuration(
  attempts: AttemptDurationFields[]
): number | null {
  const durations = attempts
    .filter((attempt) => {
      const finished = attempt.is_finished ?? attempt.finished ?? false
      if (!finished) {
        return false
      }
      return attempt.stat_eligible ?? isTrainerMode(attempt.mode)
    })
    .map(attempt => attempt.execution_time_minutes)
    .filter((value): value is number => value != null && Number.isFinite(value))
  if (!durations.length) {
    return null
  }
  return durations.reduce((sum, value) => sum + value, 0) / durations.length
}

export interface AttemptCountFields {
  finished_attempts_count?: number
  /** Поле строки сводки по ученикам (`AnalyticsStudentRow`). */
  finished_attempts?: number
  draft_attempts_count?: number
  live_attempts_count?: number
  stat_eligible_attempts_count?: number
  finished_count?: number
  draft_count?: number
  live_count?: number
  stat_eligible_count?: number
}

export interface AttemptCounts {
  finished: number | null
  trainerDrafts: number | null
  liveOnly: number | null
  statEligible: number | null
}

export function resolveAttemptCounts(fields: AttemptCountFields): AttemptCounts {
  return {
    finished: fields.finished_attempts_count ?? fields.finished_count ?? fields.finished_attempts ?? null,
    trainerDrafts: fields.draft_attempts_count ?? fields.draft_count ?? null,
    liveOnly: fields.live_attempts_count ?? fields.live_count ?? null,
    statEligible: fields.stat_eligible_attempts_count ?? fields.stat_eligible_count ?? null
  }
}

/** Явная подпись счётчиков попыток строки/ученика (без путаницы режимов). */
export function attemptCountsCaption(fields: AttemptCountFields): string {
  const counts = resolveAttemptCounts(fields)
  if (Object.values(counts).every(value => value == null)) {
    return ''
  }
  const value = (count: number | null) => count == null ? '—' : String(count)
  return `завершено: ${value(counts.finished)}`
    + ` · черновики тренажёра: ${value(counts.trainerDrafts)}`
    + ` · не в зачёте: ${value(counts.liveOnly)}`
    + ` · в статистике: ${value(counts.statEligible)}`
}

export interface HomeworkLike extends AttemptFlagFields {
  submitted?: boolean
  on_time?: boolean
}

export interface HomeworkStatusPresentation {
  /** Засчитано ли ДЗ как выполненное (live-only — только если уже было выполнено ранее). */
  submitted: boolean
  label: string
  color: 'success' | 'info' | 'warning' | 'neutral'
  title: string
}

/**
 * Подпись статуса ДЗ в журналах.
 *
 * Trainer-черновик даёт прогресс/выполнение. Live-only без ранее сданной
 * попытки — «не сдано»; если же `submitted=true` (предыдущая stat-eligible
 * попытка уже засчитана), выполнение сохраняется, а новая live-попытка лишь
 * не участвует в зачёте.
 */
export function presentHomeworkStatus(hw: HomeworkLike): HomeworkStatusPresentation {
  const kind = attemptStatKind(hw)
  if (kind === 'live_only') {
    if (hw.submitted) {
      return {
        submitted: true,
        label: 'Выполнено · новая попытка, не в зачёте',
        color: 'success',
        title: 'Домашнее задание выполнено ранее; новая незавершённая проверочная — не учитывается в статистике и не засчитывается как выполнение'
      }
    }
    return {
      submitted: false,
      label: 'Не сдано · новая попытка, не в зачёте',
      color: 'warning',
      title: 'Незавершённая проверочная — не учитывается в статистике и не засчитывается как выполненное ДЗ'
    }
  }
  const submitted = Boolean(hw.submitted)
  if (submitted) {
    if (kind === 'trainer_draft') {
      return {
        submitted: true,
        label: 'Выполнено · черновик тренажёра',
        color: 'info',
        title: 'Черновик тренажёра засчитан как выполненное ДЗ; попытка не завершена (is_finished=false)'
      }
    }
    if (hw.on_time) {
      return { submitted: true, label: 'Сдано в срок', color: 'success', title: 'Домашнее задание выполнено в срок' }
    }
    return {
      submitted: true,
      label: 'Сдано с опозданием',
      color: 'warning',
      title: 'Домашнее задание выполнено позже срока'
    }
  }
  if (kind === 'trainer_draft') {
    return {
      submitted: false,
      label: 'В работе · черновик тренажёра',
      color: 'info',
      title: 'Черновик тренажёра в работе: прогресс учитывается, но ДЗ ещё не выполнено'
    }
  }
  return { submitted: false, label: 'Не сдано', color: 'neutral', title: 'Домашнее задание не выполнено' }
}

/** KPI «Сдано в срок»: включает черновики тренажёра и live-only с уже выполненным ДЗ. */
export function homeworkOnTimeCount(items: HomeworkLike[]): number {
  return items.filter((item) => {
    const view = presentHomeworkStatus(item)
    return view.submitted && Boolean(item.on_time)
  }).length
}
