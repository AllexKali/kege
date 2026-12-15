import type {
  AnalyticsModeFilter,
  AssignmentResponse,
  AttemptRule,
  DynamicsAttemptPoint,
  DynamicsDenominator,
  DynamicsGroupSeries,
  DynamicsGroupSeriesRow,
  DynamicsGroupTimePoint,
  DynamicsHeatmapTask,
  DynamicsParams,
  DynamicsPeriodGranularity,
  DynamicsScope
} from '~/types/api'
import { formatPercent } from '~/utils/charts'
import { isRealAttemptId } from '~/utils/analyticsOverview'

/**
 * Чистые помощники вкладки «Динамика» (ТЗ №3, этап 2).
 *
 * Контракт — фактический ответ `GET /api/v1/analytics/dynamics`
 * (`build_dynamics_report`). Здесь только расчёты и подписи без DOM и Chart.js:
 * группировка реальных попыток в серии, сортировка строк тепловой карты,
 * сериализация фильтров и защита от несуществующих переходов в разбор.
 */

/**
 * Sentinel UI-опции «Все» для USelectMenu: пустое значение `''` запрещено
 * компонентом ComboboxItem, поэтому выбранное «Все» хранится как sentinel и
 * преобразуется в отсутствие фильтра при сборке параметров запроса.
 */
export const DYNAMICS_ALL_OPTION = 'all'

/** По умолчанию линия показывает все завершённые попытки: иначе пересдачи не видны. */
export const DEFAULT_DYNAMICS_ATTEMPT_RULE: AttemptRule = 'all'

/** Контроль по умолчанию: тренажёр учитывается только при явном выборе. */
export const DEFAULT_DYNAMICS_MODE: AnalyticsModeFilter = 'control'

export const DYNAMICS_SCOPE_OPTIONS: Array<{ value: DynamicsScope, label: string }> = [
  { value: 'student', label: 'Ученик' },
  { value: 'group', label: 'Группа' }
]

/** По умолчанию групповые периоды считаются по дням UTC. */
export const DEFAULT_DYNAMICS_GRANULARITY: DynamicsPeriodGranularity = 'day'

export const DYNAMICS_GRANULARITY_OPTIONS: Array<{
  value: DynamicsPeriodGranularity
  label: string
}> = [
  { value: 'day', label: 'По дням' },
  { value: 'week', label: 'По неделям' }
]

export function dynamicsGranularityLabel(value: DynamicsPeriodGranularity | string | null | undefined): string {
  if (value === 'week') return 'По неделям'
  if (value === 'day') return 'По дням'
  return value ?? '—'
}

/** Состояние фильтров вкладки «Динамика». */
export interface DynamicsFilterState {
  scope: DynamicsScope
  subject: string
  studentId: string
  groupId: string
  variantId: string
  assignmentId: string
  mode: AnalyticsModeFilter
  attemptRule: AttemptRule
  dateFrom: string
  dateTo: string
  /** Гранулярность групповой time-series; для ученика не отправляется. */
  periodGranularity: DynamicsPeriodGranularity
}

export function defaultDynamicsFilters(): DynamicsFilterState {
  return {
    scope: 'student',
    subject: '',
    studentId: '',
    groupId: '0',
    variantId: '',
    assignmentId: '',
    mode: DEFAULT_DYNAMICS_MODE,
    attemptRule: DEFAULT_DYNAMICS_ATTEMPT_RULE,
    dateFrom: '',
    dateTo: '',
    periodGranularity: DEFAULT_DYNAMICS_GRANULARITY
  }
}

/** Минимум полей назначения, нужный для перехода из deep-link в «Динамику». */
export type DynamicsAssignmentRef = Pick<
  AssignmentResponse,
  'id' | 'subject' | 'mode' | 'test_template_id' | 'group_id' | 'student_id'
>

/**
 * Фильтры «Динамики» по назначению из deep-link.
 *
 * Назначение адресуется группе XOR ученику: для группового включаем область
 * «группа» и `groupId`, для индивидуального — область «ученик» и `studentId`.
 * Иначе остаётся область по умолчанию (`student`) без выбранного ученика, и
 * вкладка показывает подсказку вместо данных.
 */
export function dynamicsFiltersForAssignment(
  assignment: DynamicsAssignmentRef,
  currentSubject = ''
): Partial<DynamicsFilterState> {
  const patch: Partial<DynamicsFilterState> = {
    subject: assignment.subject ?? currentSubject,
    mode: assignment.mode === 'trainer' ? 'trainer' : 'control',
    variantId: String(assignment.test_template_id),
    scope: assignment.group_id != null ? 'group' : 'student',
    assignmentId: String(assignment.id)
  }
  if (assignment.group_id != null) {
    patch.groupId = String(assignment.group_id)
    patch.studentId = ''
  } else {
    patch.groupId = '0'
    patch.studentId = assignment.student_id ?? ''
  }
  return patch
}

/**
 * Применимо ли назначение к выбранной цели среза.
 *
 * Для группы доступны только групповые назначения этой группы (backend
 * отвечает 422 на назначение другой группы). Для ученика — только его
 * индивидуальные назначения: состав группы в справочнике недоступен, а чужое
 * или групповое назначение дают пустой/несовместимый срез.
 */
export function dynamicsAssignmentTargetApplies(
  assignment: Pick<AssignmentResponse, 'group_id' | 'student_id'>,
  scope: DynamicsScope,
  groupId: string,
  studentId: string
): boolean {
  if (scope === 'group') {
    return assignment.group_id != null
      && groupId !== ''
      && groupId !== '0'
      && String(assignment.group_id) === groupId
  }
  const student = studentId.trim()
  return student !== '' && assignment.student_id === student
}

export type BuildDynamicsParamsResult
  = | { kind: 'params', params: DynamicsParams }
    | { kind: 'hint', hint: string }
    | { kind: 'error', error: string }

/**
 * Собирает параметры запроса динамики.
 *
 * `hint` — не выбран обязательный фильтр: запрос не отправляем, показываем подсказку.
 * `error` — противоречивая комбинация (например, начало периода позже конца).
 */
export function buildDynamicsParams(state: DynamicsFilterState): BuildDynamicsParamsResult {
  const subject = state.subject.trim()
  if (!subject) {
    return { kind: 'hint', hint: 'Выберите предмет: динамика считается в рамках одного предмета' }
  }
  if (state.scope === 'student' && !state.studentId.trim()) {
    return { kind: 'hint', hint: 'Выберите ученика или переключите область на группу' }
  }
  if (state.scope === 'group' && (!state.groupId || state.groupId === '0')) {
    return { kind: 'hint', hint: 'Выберите группу или переключите область на ученика' }
  }
  if (state.dateFrom && state.dateTo && state.dateFrom > state.dateTo) {
    return { kind: 'error', error: 'Дата начала периода позже даты окончания' }
  }
  const params: DynamicsParams = {
    subject,
    mode: state.mode,
    attemptRule: state.attemptRule,
    dateFrom: state.dateFrom || undefined,
    dateTo: state.dateTo || undefined
  }
  if (state.scope === 'student') {
    params.studentId = state.studentId.trim()
  } else {
    params.groupId = Number(state.groupId)
    params.periodGranularity = state.periodGranularity || DEFAULT_DYNAMICS_GRANULARITY
  }
  if (state.variantId && state.variantId !== DYNAMICS_ALL_OPTION) {
    params.testTemplateId = Number(state.variantId)
  }
  if (state.assignmentId && state.assignmentId !== DYNAMICS_ALL_OPTION) {
    params.assignmentId = Number(state.assignmentId)
  }
  return { kind: 'params', params }
}

/** Сериализация query: пустые значения не отправляем, `scope` выводится из student/group. */
export function dynamicsQuery(params: DynamicsParams): Record<string, string | number> {
  const query: Record<string, string | number> = { subject: params.subject }
  if (params.studentId) {
    query.student_id = params.studentId
  }
  if (params.groupId != null) {
    query.group_id = params.groupId
  }
  if (params.testTemplateId != null) {
    query.test_template_id = params.testTemplateId
  }
  if (params.assignmentId != null) {
    query.assignment_id = params.assignmentId
  }
  if (params.mode) {
    query.mode = params.mode
  }
  if (params.attemptRule) {
    query.attempt_rule = params.attemptRule
  }
  if (params.dateFrom) {
    query.date_from = params.dateFrom
  }
  if (params.dateTo) {
    query.date_to = params.dateTo
  }
  if (params.periodGranularity) {
    query.period_granularity = params.periodGranularity
  }
  return query
}

export function dynamicsScopeLabel(scope: DynamicsScope): string {
  return scope === 'group' ? 'Группа' : 'Ученик'
}

/** Серия линии: пересдачи одного варианта одного ученика по разным назначениям. */
export interface DynamicsSeriesGroup {
  series_key: string
  student_id: string
  username: string
  subject: string
  test_template_id: number
  variant_title: string | null
  points: DynamicsAttemptPoint[]
}

/** Ключ серии по контракту: `(student_id, subject, test_template_id)`. */
export function dynamicsSeriesKey(
  point: Pick<DynamicsAttemptPoint, 'student_id' | 'subject' | 'test_template_id'>
): string {
  return `${point.student_id}:${point.subject}:${point.test_template_id}`
}

/** Момент сортировки/оси точки: завершение, иначе старт (для черновика тренажёра). */
export function dynamicsPointMoment(point: Pick<DynamicsAttemptPoint, 'finished_at' | 'started_at'>): string {
  return point.finished_at ?? point.started_at ?? ''
}

function comparePoints(a: DynamicsAttemptPoint, b: DynamicsAttemptPoint): number {
  const byFinished = dynamicsPointMoment(a).localeCompare(dynamicsPointMoment(b))
  if (byFinished !== 0) {
    return byFinished
  }
  const byStarted = String(a.started_at ?? '').localeCompare(String(b.started_at ?? ''))
  if (byStarted !== 0) {
    return byStarted
  }
  return a.attempt_id.localeCompare(b.attempt_id)
}

/** Точка-черновик тренажёра: не завершена, но stat-eligible. */
export function isTrainerDraftPoint(
  point: Pick<DynamicsAttemptPoint, 'is_finished' | 'is_draft' | 'stat_eligible' | 'finished_at'>
): boolean {
  const finished = point.is_finished ?? point.finished_at != null
  return !finished && Boolean(point.is_draft || point.finished_at == null) && point.stat_eligible !== false
}

/** Подпись статуса точки динамики: завершена или черновик тренажёра (учтён). */
export function dynamicsPointStatusLabel(point: DynamicsAttemptPoint): string {
  if (point.is_finished || point.finished_at != null) {
    return 'Завершена'
  }
  return point.stat_eligible === false
    ? 'Новая попытка, не в зачёте'
    : 'Черновик тренажёра (учтён в статистике)'
}

export function dynamicsPointStatusColor(
  point: DynamicsAttemptPoint
): 'success' | 'info' | 'warning' {
  if (point.is_finished || point.finished_at != null) return 'success'
  return point.stat_eligible === false ? 'warning' : 'info'
}

/** Длительность в динамике только для физически завершённых точек. */
export function dynamicsPointDurationMinutes(
  point: DynamicsAttemptPoint
): number | null {
  const finished = point.is_finished ?? point.finished_at != null
  return finished ? point.execution_time_minutes : null
}

/**
 * Группирует реальные попытки в серии.
 *
 * Ключ берётся из `series_key` backend с запасным вычислением `(student, subject,
 * test_template)`: пересдачи одного варианта из разных назначений остаются одной
 * серией, а `assignment_id` сохраняется в каждой точке. Точки упорядочены по
 * завершению, старту и id попытки — линия не зависит от порядка ответа backend.
 */
export function groupAttemptSeries(attempts: DynamicsAttemptPoint[]): DynamicsSeriesGroup[] {
  const groups = new Map<string, DynamicsSeriesGroup>()
  for (const point of attempts) {
    const key = point.series_key || dynamicsSeriesKey(point)
    const existing = groups.get(key)
    if (existing) {
      existing.points.push(point)
      continue
    }
    groups.set(key, {
      series_key: key,
      student_id: point.student_id,
      username: point.username,
      subject: point.subject,
      test_template_id: point.test_template_id,
      variant_title: point.variant_title,
      points: [point]
    })
  }
  const series = [...groups.values()]
  for (const group of series) {
    group.points.sort(comparePoints)
  }
  return series.sort(
    (a, b) =>
      String(a.username ?? '').localeCompare(String(b.username ?? ''))
      || String(a.variant_title ?? '').localeCompare(String(b.variant_title ?? ''))
      || a.test_template_id - b.test_template_id
  )
}

/** Подпись серии: вариант, а для группы учеников ещё и ученик. */
export function seriesLabel(series: DynamicsSeriesGroup, withStudent: boolean): string {
  const variant = series.variant_title ?? `Вариант #${series.test_template_id}`
  if (!withStudent) {
    return variant
  }
  return `${series.username || 'Ученик'} · ${variant}`
}

/** Точки для таблицы: свежие сверху, порядок детерминирован. */
export function sortAttemptsNewestFirst(attempts: DynamicsAttemptPoint[]): DynamicsAttemptPoint[] {
  return [...attempts].sort((a, b) => comparePoints(b, a))
}

/**
 * Переход в разбор попытки: только для настоящего `attempt_id`.
 * Динамика не создаёт синтетических попыток, но защита остаётся общей с Этапом 1.
 */
export function attemptDrilldown(
  point: Pick<DynamicsAttemptPoint, 'attempt_id'> | null | undefined
): string | null {
  if (!point) {
    return null
  }
  return isRealAttemptId(point.attempt_id) ? point.attempt_id : null
}

/**
 * Подпись знаменателя динамики: кого считаем, сколько попыток/серий/вариантов
 * попало в расчёт и сколько наблюдений осталось на проверке.
 */
export function dynamicsSampleCaption(
  who: string | null | undefined,
  denominator: DynamicsDenominator | null | undefined
): string {
  if (!denominator) {
    return ''
  }
  const label = who && who.trim() ? who : 'Срез'
  const finished = denominator.finished_attempts_count ?? denominator.finished_count
  const drafts = denominator.trainer_draft_attempts_count ?? denominator.draft_count
  const live = denominator.live_attempts_count ?? denominator.live_count
  const eligible = denominator.stat_eligible_attempts_count ?? denominator.stat_eligible_count
  const parts = [
    `${label} · учеников: ${denominator.students_count}`,
    `точек в статистике: ${denominator.attempts_count}`,
    `завершённых попыток: ${finished ?? denominator.attempts_count}`,
    `выбрано правилом: ${denominator.selected_attempts_count}`,
    `серий: ${denominator.series_count}`,
    `вариантов: ${denominator.variants_count}`,
    `на проверке: ${denominator.pending_observations} ответов (вне знаменателя)`
  ]
  if (drafts != null) {
    parts.push(`черновиков тренажёра: ${drafts}`)
  }
  if (live != null) {
    parts.push(`не в зачёте: ${live}`)
  }
  if (eligible != null) {
    parts.push(`учитывается в статистике: ${eligible}`)
  }
  return parts.join(' · ')
}

function countText(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) ? String(value) : '—'
}

/**
 * Подпись группового агрегата: ученики в знаменателе среднего, все участники
 * (включая pending-only), попытки и pending по варианту.
 */
export function groupSeriesCaption(row: DynamicsGroupSeriesRow | null | undefined): string {
  if (!row) {
    return ''
  }
  return `учеников с оценкой (знаменатель среднего балла): ${countText(row.students_count)}`
    + ` · участников: ${countText(row.participants_count)}`
    + ` · попыток: ${row.attempts_count}`
    + ` · баллы: ${row.earned_points}/${row.max_points_total}`
    + ` · на проверке: ${row.pending_count}`
}

/** Подпись участников среза `group_series`: graded-ученики и все участники. */
export function groupSeriesScopeCaption(
  groupSeries: Pick<DynamicsGroupSeries, 'students_count' | 'participants_count'> | null | undefined
): string {
  if (!groupSeries) {
    return ''
  }
  return `учеников с оценкой (знаменатель среднего балла): ${countText(groupSeries.students_count)}`
    + ` · участников: ${countText(groupSeries.participants_count)}`
}

/**
 * Дата начала UTC-периода в локальном формате без сдвига дня:
 * `2026-01-05` → `05.01.2026`. Период — календарная дата, не момент времени.
 */
export function periodStartLabel(value: string | null | undefined): string {
  if (!value) {
    return '—'
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value)
  if (!match) {
    return value
  }
  return `${match[3]}.${match[2]}.${match[1]}`
}

/** Подпись периода: для недели — её понедельник UTC. */
export function groupTimePeriodLabel(
  point: Pick<DynamicsGroupTimePoint, 'period_start'>,
  granularity: DynamicsPeriodGranularity
): string {
  const date = periodStartLabel(point.period_start)
  return granularity === 'week' ? `Неделя с ${date}` : date
}

/** Пустой период: не было ни начатых, ни завершённых, ни выбранных попыток. */
export function groupTimePointIsEmpty(
  point: Pick<DynamicsGroupTimePoint, 'started' | 'completed' | 'attempts'>
    & Partial<Pick<DynamicsGroupTimePoint, 'trainer_drafts' | 'live' | 'stat_eligible'>>
): boolean {
  return point.started === 0
    && point.completed === 0
    && point.attempts === 0
    && (point.trainer_drafts ?? 0) === 0
    && (point.live ?? 0) === 0
    && (point.stat_eligible ?? 0) === 0
}

/** Отображаемые значения строки групповой time-series (включая знаменатели). */
export interface GroupTimePointDisplay {
  key: string
  periodLabel: string
  attemptsText: string
  /** Ученики с оценёнными попытками — знаменатель avg_score. */
  studentsText: string
  /** Все участники периода с выбранными попытками (включая pending-only). */
  participantsText: string
  avgScoreText: string
  completionRateText: string
  /** Завершённые / начатые попытки периода — знаменатель completion_rate. */
  completionFractionText: string
  /** Черновики тренажёра периода (учтены в статистике). */
  trainerDraftsText: string
  /** Live-only exam/simulation периода (не в зачёте). */
  liveText: string
  /** Stat-eligible попытки периода: завершённые + черновики тренажёра. */
  statEligibleText: string
  isEmpty: boolean
}

/**
 * Готовит строку таблицы/подписи для точки групповой time-series.
 *
 * `avg_score` и `completion_rate` — проценты 0..100 с backend; пустые значения
 * показываются как «—», а не как 0%. Знаменатели выводятся явно:
 * `students_count` — ученики с оценёнными попытками (знаменатель avg_score),
 * `participants_count` — все участники периода (включая только pending),
 * `completed/started` — основа completion_rate (правило `attempt_rule` к нему
 * не применяется).
 */
export function groupTimePointDisplay(
  point: DynamicsGroupTimePoint,
  granularity: DynamicsPeriodGranularity
): GroupTimePointDisplay {
  const empty = groupTimePointIsEmpty(point)
  return {
    key: point.period_start,
    periodLabel: groupTimePeriodLabel(point, granularity),
    attemptsText: String(point.attempts),
    studentsText: countText(point.students_count),
    participantsText: countText(point.participants_count),
    avgScoreText: empty ? '—' : formatPercent(point.avg_score),
    completionRateText: formatPercent(point.completion_rate),
    completionFractionText: `${point.completed}/${point.started}`,
    trainerDraftsText: countText(point.trainer_drafts),
    liveText: countText(point.live),
    statEligibleText: countText(point.stat_eligible),
    isEmpty: empty
  }
}

/** Подпись групповой time-series: периоды, пустые периоды и формулы знаменателей. */
export function groupTimeSeriesCaption(
  points: DynamicsGroupTimePoint[],
  granularity: DynamicsPeriodGranularity
): string {
  const emptyCount = points.filter(groupTimePointIsEmpty).length
  return `Периоды: ${points.length} (${dynamicsGranularityLabel(granularity)} UTC)`
    + ` · пустых периодов: ${emptyCount}`
    + ' · доля завершённых: физически завершённые / начатые × 100 (правило попыток не применяется)'
    + ' · черновики тренажёра — учитываются в статистике; новые попытки, не в зачёте — незавершённые проверочные'
    + ' · учитывается в статистике = завершённые попытки + черновики тренажёра (знаменатель метрик)'
    + ' · средний балл — среднее по ученикам сырого процента выбранных учитываемых в статистике попыток'
    + ' · знаменатель среднего балла — ученики с оценёнными попытками периода'
    + ' · участники — все участники периода, включая только находящихся на проверке (в среднее не входят)'
}

/**
 * Строка тепловой карты задания: номер, вариант и позиция для подписи.
 * Ключ backend (`subject:test_template_id:task_id:position`) уже разделяет варианты.
 */
export function heatmapTaskTitle(task: DynamicsHeatmapTask): string {
  const variant = task.variant_title ?? `Вариант #${task.test_template_id}`
  return `№${task.number} · ${variant}`
}

/** Ключ строки: используем ключ backend, иначе собираем его из полей. */
export function heatmapTaskKey(
  task: Pick<DynamicsHeatmapTask, 'key' | 'subject' | 'test_template_id' | 'task_id' | 'position'>
): string {
  return task.key
    || `${task.subject}:${task.test_template_id}:${task.task_id}:${task.position}`
}

/** Порядок строк: по варианту и позиции задания в нём. */
export function sortHeatmapTasks(tasks: DynamicsHeatmapTask[]): DynamicsHeatmapTask[] {
  return [...tasks].sort(
    (a, b) =>
      String(a.variant_title ?? '').localeCompare(String(b.variant_title ?? ''))
      || a.test_template_id - b.test_template_id
      || a.position - b.position
  )
}

export function heatmapRowKey(task: DynamicsHeatmapTask): string {
  return `${heatmapTaskKey(task)}`
}

/** Тон ячейки по сырому проценту: цвет — подсказка, значения есть в тексте. */
export function heatmapCellTone(task: DynamicsHeatmapTask | null | undefined): string {
  if (!task) {
    return 'text-muted'
  }
  const value = task.raw_score_percent
  if (value == null) {
    return 'text-muted'
  }
  if (value >= 70) {
    return 'bg-success/15 text-success'
  }
  if (value >= 40) {
    return 'bg-warning/15 text-warning'
  }
  return 'bg-error/15 text-error'
}

/** Текст строки: сырые баллы и сырой процент (mastery выводится отдельно). */
export function heatmapCellText(task: DynamicsHeatmapTask | null | undefined): string {
  if (!task) {
    return '—'
  }
  const percent = task.raw_score_percent == null
    ? '—'
    : `${task.raw_score_percent.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
  return `${task.earned_points}/${task.max_points_total} · ${percent}`
}

/** Подсказка строки: mastery, pending и знаменатель наблюдений. */
export function heatmapCellHint(task: DynamicsHeatmapTask | null | undefined): string {
  if (!task) {
    return 'Нет данных'
  }
  const mastery = task.mastery_percent == null
    ? 'mastery: —'
    : `mastery: ${task.mastery_percent.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
  return [
    heatmapTaskTitle(task),
    `набрано ${task.earned_points} из ${task.max_points_total}`,
    mastery,
    `в знаменателе: ${task.graded_count}`,
    `на проверке: ${task.pending_count}`,
    `нет ответа: ${task.no_answer_count}`,
    `учеников: ${task.students_count}`,
    `попыток: ${task.attempts_count}`
  ].join(' · ')
}
