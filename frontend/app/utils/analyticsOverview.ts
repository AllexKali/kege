import type {
  AnalyticsCellStatus,
  AnalyticsModeFilter,
  AnalyticsOverviewScope,
  AnalyticsRowStatus,
  AnalyticsStatusFilter,
  AssignmentMode,
  AttemptRule,
  VariantOverviewCell,
  VariantOverviewFunnel,
  VariantOverviewParams,
  VariantOverviewTask
} from '~/types/api'

export const DEFAULT_ATTEMPT_RULE: AttemptRule = 'last_finished'

/** Явная подпись агрегата best_by_task: его нельзя выдавать за отдельную попытку. */
export const BEST_BY_TASK_LABEL = 'Сводный максимум по заданиям, не отдельная попытка'
export const BEST_BY_TASK_HINT = 'Для каждого задания берётся максимум балла среди stat-eligible попыток ученика (завершённые + черновики тренажёра). Это вычисляемый показатель: он может быть выше результата любой отдельной попытки, поэтому переход в разбор попытки по строке или ячейке недоступен. Очередь проверки по ученику для работ «на проверке» остаётся доступной.'

export type AnalyticsTab = 'variant' | 'students' | 'dynamics'

/**
 * Вкладка из legacy-query `?tab=students|dynamics`; неизвестные значения → «По варианту».
 */
export function resolveAnalyticsTab(query: Record<string, unknown> | undefined): AnalyticsTab {
  if (query?.tab === 'students') {
    return 'students'
  }
  if (query?.tab === 'dynamics') {
    return 'dynamics'
  }
  return 'variant'
}

/** Состояние фильтров разбора варианта (для сборки query и тестов). */
export interface VariantOverviewFilterState {
  variantId?: string
  scopeMode: AnalyticsOverviewScope
  selectedAssignmentId: string
  groupId: string
  selectedStudentIds: string[]
  attemptRule: AttemptRule
  bestByTask: boolean
  statusFilter: AnalyticsStatusFilter
  modeFilter: AnalyticsModeFilter
  dateFrom: string
  dateTo: string
  page: number
  pageSize: number
}

export function defaultOverviewFilters(): VariantOverviewFilterState {
  return {
    scopeMode: 'all',
    selectedAssignmentId: '',
    groupId: '0',
    selectedStudentIds: [],
    attemptRule: DEFAULT_ATTEMPT_RULE,
    bestByTask: false,
    statusFilter: 'all',
    modeFilter: 'control',
    dateFrom: '',
    dateTo: '',
    page: 1,
    pageSize: 50
  }
}

export type BuildOverviewParamsResult
  = | { params: VariantOverviewParams, error?: undefined }
    | { params?: undefined, error: string }

/**
 * Проверяет область и собирает параметры overview.
 * Невалидная область (назначение/группа/ученики) не отправляет запрос:
 * иначе `scopeMode=group` с `groupId=0` ушёл бы как «все назначения».
 */
export function buildVariantOverviewParams(
  state: VariantOverviewFilterState
): BuildOverviewParamsResult {
  if (state.scopeMode === 'assignment' && !state.selectedAssignmentId.trim()) {
    return { error: 'Выберите назначение в фильтре области' }
  }
  if (state.scopeMode === 'group' && (!state.groupId || state.groupId === '0')) {
    return { error: 'Выберите конкретную группу в фильтре области' }
  }
  const studentIds = state.selectedStudentIds
    .map(id => id.trim())
    .filter(Boolean)
  if (state.scopeMode === 'students' && !studentIds.length) {
    return { error: 'Выберите хотя бы одного ученика в фильтре области' }
  }
  const params: VariantOverviewParams = {
    attemptRule: state.attemptRule,
    bestByTask: state.bestByTask,
    status: state.statusFilter,
    mode: state.modeFilter,
    dateFrom: state.dateFrom || undefined,
    dateTo: state.dateTo || undefined,
    page: state.page,
    pageSize: state.pageSize
  }
  if (state.scopeMode === 'assignment') {
    params.assignmentId = Number(state.selectedAssignmentId)
  } else if (state.scopeMode === 'group') {
    params.groupId = Number(state.groupId)
  } else if (state.scopeMode === 'without_group') {
    params.withoutGroup = true
  } else if (state.scopeMode === 'students') {
    params.studentIds = studentIds
  }
  return { params }
}

/**
 * Консервативные шаги уменьшения page_size при 422 «Матрица слишком большая»,
 * когда аналитики ещё нет и число заданий неизвестно. Список конечен, поэтому
 * автоматическое восстановление не может уйти в бесконечный цикл.
 */
export const MATRIX_FALLBACK_PAGE_SIZES = [10, 1] as const

export function nextPageSizeAfterMatrixError(current: number): number | null {
  if (!Number.isFinite(current) || current <= 1) {
    return null
  }
  for (const candidate of MATRIX_FALLBACK_PAGE_SIZES) {
    if (candidate < current) {
      return candidate
    }
  }
  return null
}

function analyticsErrorStatus(err: unknown): number | null {
  if (!err || typeof err !== 'object') {
    return null
  }
  const error = err as {
    status?: unknown
    statusCode?: unknown
    response?: { status?: unknown }
  }
  const raw = error.status ?? error.statusCode ?? error.response?.status
  return typeof raw === 'number' ? raw : null
}

function analyticsErrorText(err: unknown): string {
  if (!err || typeof err !== 'object') {
    return ''
  }
  const error = err as { data?: { detail?: unknown }, message?: unknown }
  const detail = error.data?.detail
  if (typeof detail === 'string') {
    return detail
  }
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === 'object' && 'msg' in item) {
          return String((item as { msg?: unknown }).msg ?? '')
        }
        return ''
      })
      .join(' ')
  }
  return typeof error.message === 'string' ? error.message : ''
}

/** 422 от overview: страница матрицы превышает лимит ячеек. */
export function isMatrixTooLargeError(err: unknown): boolean {
  if (analyticsErrorStatus(err) !== 422) {
    return false
  }
  const message = analyticsErrorText(err)
  return /матриц/i.test(message) && /(слишком|page_size)/i.test(message)
}

/** Сбрасывает назначение/группу, которых нет в списках выбранного варианта. */
export function pruneDependentVariantFilters(
  state: { selectedAssignmentId: string, groupId: string },
  assignmentValues: string[],
  groupValues: string[]
): { selectedAssignmentId: string, groupId: string } {
  return {
    selectedAssignmentId: state.selectedAssignmentId && !assignmentValues.includes(state.selectedAssignmentId)
      ? ''
      : state.selectedAssignmentId,
    groupId: state.groupId !== '0' && !groupValues.includes(state.groupId)
      ? '0'
      : state.groupId
  }
}

/** Лимит backend на число ячеек матрицы (page_size × tasks). */
export const MATRIX_MAX_CELLS = 10000
export const PAGE_SIZE_OPTIONS = [10, 25, 50, 100, 200]

/** Подходит ли назначение под фильтр режима (control = exam + simulation). */
export function assignmentMatchesMode(
  mode: AssignmentMode | null | undefined,
  filter: AnalyticsModeFilter
): boolean {
  if (filter === 'all') {
    return true
  }
  if (filter === 'control') {
    return mode === 'exam' || mode === 'simulation'
  }
  return mode === filter
}

/**
 * Ближайшее допустимое значение page_size из списка.
 * Если текущее допустимо — остаётся, иначе берётся максимально допустимое,
 * чтобы не отправлять backend недопустимый page_size и не получать 422.
 */
export function clampPageSizeToOptions(
  current: number | undefined,
  options: number[],
  fallback = 50
): number {
  if (!options.length) {
    return current != null && current > 0 ? current : fallback
  }
  if (current != null && options.includes(current)) {
    return current
  }
  return options[options.length - 1]!
}

/**
 * Безопасные размеры страницы: не даём выбрать page_size, при котором
 * page_size × число заданий превысит лимит backend (иначе API вернёт 422).
 */
export function safePageSizeOptions(
  taskCount: number,
  current?: number,
  maxCells: number = MATRIX_MAX_CELLS
): number[] {
  const maxSafe = taskCount > 0
    ? Math.max(1, Math.min(200, Math.floor(maxCells / taskCount)))
    : 200
  const options = PAGE_SIZE_OPTIONS.filter(size => size <= maxSafe)
  if (current != null && current > 0 && current <= maxSafe && !options.includes(current)) {
    options.push(current)
  }
  if (!options.length) {
    options.push(Math.min(200, maxSafe))
  }
  return [...new Set(options)].sort((a, b) => a - b)
}

/** Кто уже приступил: KPI для вкладки «Ученики» (без doughnut). */
export function studentActivitySummary(students: Array<{ attempts_count: number }>): {
  total: number
  active: number
  inactive: number
  percent: number | null
} {
  const total = students.length
  const active = students.filter(student => student.attempts_count > 0).length
  return {
    total,
    active,
    inactive: Math.max(0, total - active),
    percent: total > 0 ? Math.round((active / total) * 1000) / 10 : null
  }
}

export const SCOPE_OPTIONS: Array<{ value: AnalyticsOverviewScope, label: string }> = [
  { value: 'all', label: 'Все назначения варианта' },
  { value: 'assignment', label: 'Конкретное назначение' },
  { value: 'group', label: 'Конкретная группа' },
  { value: 'without_group', label: 'Без группы' },
  { value: 'students', label: 'Выбранные ученики' }
]

export const ATTEMPT_RULE_OPTIONS: Array<{ value: AttemptRule, label: string }> = [
  { value: 'last_finished', label: 'Последняя завершённая' },
  { value: 'best_finished', label: 'Лучшая завершённая' },
  { value: 'first_finished', label: 'Первая завершённая' },
  { value: 'all', label: 'Все завершённые попытки' }
]

/**
 * Варианты правила попыток с учётом режима: в `trainer` черновики
 * участвуют наравне с завершёнными, поэтому подпись не должна обещать
 * «только завершённые».
 */
export function attemptRuleOptions(
  mode?: AnalyticsModeFilter | string | null
): Array<{ value: AttemptRule, label: string }> {
  if (mode === 'trainer') {
    return [
      { value: 'last_finished', label: 'Последняя (завершённые + черновики тренажёра)' },
      { value: 'best_finished', label: 'Лучшая (завершённые + черновики тренажёра)' },
      { value: 'first_finished', label: 'Первая (завершённые + черновики тренажёра)' },
      { value: 'all', label: 'Все (завершённые + черновики тренажёра)' }
    ]
  }
  if (mode === 'all') {
    return [
      { value: 'last_finished', label: 'Последняя (завершённые контрольные + черновики тренажёра)' },
      { value: 'best_finished', label: 'Лучшая (завершённые контрольные + черновики тренажёра)' },
      { value: 'first_finished', label: 'Первая (завершённые контрольные + черновики тренажёра)' },
      { value: 'all', label: 'Все (завершённые контрольные + черновики тренажёра)' }
    ]
  }
  return ATTEMPT_RULE_OPTIONS
}

/** Подсказка о mode-aware участии черновиков тренажёра в правиле попыток. */
export function attemptRuleHint(mode?: AnalyticsModeFilter | string | null): string {
  if (mode === 'trainer') {
    return 'В режиме «Тренажёр» сохранённые черновики участвуют в правиле попыток и статистике как тренировочные наблюдения.'
  }
  if (mode === 'all') {
    return 'Для тренажёра в правило входят и сохранённые черновики; для проверочной и станции КЕГЭ — только завершённые попытки.'
  }
  return ''
}

/** Входят ли черновики тренажёра в stat-eligible состав для выбранного режима. */
export function statEligibleIncludesTrainerDrafts(
  mode?: AnalyticsModeFilter | string | null
): boolean {
  return mode === 'trainer' || mode === 'all'
}

/**
 * Mode-aware состав stat-eligible попыток.
 *
 * В контроле (`control`/`exam`/`simulation`) черновики тренажёра не входят:
 * учитываются только завершённые попытки. В `trainer`/`all` входят и черновики.
 */
export function statEligibleModeLabel(
  mode?: AnalyticsModeFilter | string | null
): string {
  return statEligibleIncludesTrainerDrafts(mode)
    ? 'завершённые + черновики тренажёра'
    : 'только завершённые'
}

export const STATUS_FILTER_OPTIONS: Array<{ value: AnalyticsStatusFilter, label: string }> = [
  { value: 'all', label: 'Все' },
  { value: 'not_started', label: 'Не начинали' },
  { value: 'in_progress', label: 'В процессе' },
  { value: 'finished', label: 'Завершили' },
  { value: 'pending_review', label: 'Есть непроверенная часть' }
]

export const MODE_FILTER_OPTIONS: Array<{ value: AnalyticsModeFilter, label: string }> = [
  { value: 'control', label: 'Контрольные (проверочная и станция КЕГЭ)' },
  { value: 'exam', label: 'Проверочная' },
  { value: 'simulation', label: 'Станция КЕГЭ' },
  { value: 'trainer', label: 'Тренажёр' },
  { value: 'all', label: 'Все режимы' }
]

/** Сериализация query-параметров overview: пустые/ложные значения не отправляем. */
export function variantOverviewQuery(
  params: VariantOverviewParams = {}
): Record<string, string | number | boolean> {
  const query: Record<string, string | number | boolean> = {}
  if (params.assignmentId != null) {
    query.assignment_id = params.assignmentId
  }
  if (params.groupId != null) {
    query.group_id = params.groupId
  }
  if (params.withoutGroup) {
    query.without_group = true
  }
  const studentIds = (params.studentIds ?? [])
    .map(id => id.trim())
    .filter(Boolean)
  if (studentIds.length) {
    query.student_ids = studentIds.join(',')
  }
  if (params.attemptRule) {
    query.attempt_rule = params.attemptRule
  }
  if (params.bestByTask) {
    query.best_by_task = true
  }
  if (params.status) {
    query.status = params.status
  }
  if (params.mode) {
    query.mode = params.mode
  }
  if (params.dateFrom) {
    query.date_from = params.dateFrom
  }
  if (params.dateTo) {
    query.date_to = params.dateTo
  }
  if (params.page != null) {
    query.page = params.page
  }
  if (params.pageSize != null) {
    query.page_size = params.pageSize
  }
  return query
}

export type MatrixDisplayStatus = AnalyticsCellStatus | 'not_started'

export const CELL_STATUS_LABELS: Record<MatrixDisplayStatus, string> = {
  not_started: 'Не начинал',
  no_answer: 'Нет ответа',
  incorrect: 'Неверно',
  partial: 'Частично',
  correct: 'Верно',
  на_проверке: 'На проверке'
}

export const ROW_STATUS_LABELS: Record<AnalyticsRowStatus, string> = {
  not_started: 'Не начинал',
  in_progress: 'В процессе',
  finished: 'Завершил',
  pending_review: 'На проверке'
}

/** Статус ячейки с учётом строки: если ученик ещё не начинал — «не начинал». */
export function cellDisplayStatus(
  cellStatus: AnalyticsCellStatus | null | undefined,
  rowStatus: AnalyticsRowStatus
): MatrixDisplayStatus {
  if (cellStatus === 'на_проверке') {
    return 'на_проверке'
  }
  if (rowStatus === 'not_started' && (!cellStatus || cellStatus === 'no_answer')) {
    return 'not_started'
  }
  if (!cellStatus) {
    return 'no_answer'
  }
  return cellStatus
}

export function cellStatusLabel(status: MatrixDisplayStatus): string {
  return CELL_STATUS_LABELS[status] ?? 'Нет данных'
}

export function cellStatusClass(status: MatrixDisplayStatus): string {
  if (status === 'correct') {
    return 'bg-success/20 text-success border border-success/40'
  }
  if (status === 'partial') {
    return 'bg-warning/20 text-warning border border-warning/40'
  }
  if (status === 'incorrect') {
    return 'bg-error/20 text-error border border-error/40'
  }
  if (status === 'на_проверке') {
    return 'bg-info/20 text-info border border-info/40'
  }
  if (status === 'no_answer') {
    return 'bg-elevated text-muted border border-default'
  }
  return 'bg-transparent text-muted border border-dashed border-default'
}

export function cellStatusTextClass(status: MatrixDisplayStatus): string {
  if (status === 'correct') return 'text-success'
  if (status === 'partial') return 'text-warning'
  if (status === 'incorrect') return 'text-error'
  if (status === 'на_проверке') return 'text-info'
  return 'text-muted'
}

export function rowStatusLabel(status: AnalyticsRowStatus): string {
  return ROW_STATUS_LABELS[status] ?? status
}

export function rowStatusColor(
  status: AnalyticsRowStatus
): 'success' | 'warning' | 'info' | 'error' | 'neutral' {
  if (status === 'finished') return 'success'
  if (status === 'pending_review') return 'warning'
  if (status === 'in_progress') return 'info'
  if (status === 'not_started') return 'neutral'
  return 'error'
}

export function attemptRuleLabel(
  rule: AttemptRule,
  mode?: AnalyticsModeFilter | string | null
): string {
  if (mode === 'trainer') {
    if (rule === 'best_finished') return 'Лучшая stat-eligible попытка (завершённые + черновики тренажёра)'
    if (rule === 'first_finished') return 'Первая stat-eligible попытка (завершённые + черновики тренажёра)'
    if (rule === 'all') return 'Все stat-eligible попытки (завершённые + черновики тренажёра)'
    return 'Последняя stat-eligible попытка (завершённые + черновики тренажёра)'
  }
  if (mode === 'all') {
    if (rule === 'best_finished') return 'Лучшая stat-eligible попытка (завершённые контрольные + черновики тренажёра)'
    if (rule === 'first_finished') return 'Первая stat-eligible попытка (завершённые контрольные + черновики тренажёра)'
    if (rule === 'all') return 'Все stat-eligible попытки (завершённые контрольные + черновики тренажёра)'
    return 'Последняя stat-eligible попытка (завершённые контрольные + черновики тренажёра)'
  }
  if (rule === 'best_finished') return 'Лучшая завершённая попытка'
  if (rule === 'first_finished') return 'Первая завершённая попытка'
  if (rule === 'all') return 'Все завершённые попытки'
  return 'Последняя завершённая попытка'
}

export function overviewModeLabel(
  bestByTask: boolean,
  rule: AttemptRule,
  mode?: AnalyticsModeFilter | string | null
): string {
  return bestByTask ? BEST_BY_TASK_LABEL : attemptRuleLabel(rule, mode)
}

export type NewerUnfinishedAttemptKind = 'live_only' | 'trainer_draft'

export interface NewerUnfinishedAttemptRow {
  status?: AnalyticsRowStatus
  result_status?: AnalyticsRowStatus
  /** Физически выбранная попытка и последняя попытка строки (контракт overview). */
  attempt_id?: string | null
  live_attempt_id?: string | null
  /** Статус выбранного результата: false — незавершённая попытка (включая trainer draft). */
  is_finished?: boolean
  latest_attempt_mode?: AssignmentMode | null
  latest_is_finished?: boolean
  latest_is_draft?: boolean
  latest_is_live_only?: boolean
  latest_stat_eligible?: boolean
}

/**
 * Вид более новой незавершённой попытки, когда выбранный результат старый
 * (завершённый или pending), а live-статус строки — `in_progress`.
 * `live_only` — контрольная попытка вне статистики; `trainer_draft` — черновик
 * тренажёра, который уже учтён в статистике. Без метаданных latest-попытки
 * предупреждение не показываем, чтобы не приписать черновик к live-only.
 * Для незавершённого выбранного результата (pending trainer draft, в том числе
 * агрегат best_by_task с attempt_id=null) «более новой» попытки нет, если
 * live_attempt_id не отличается от физически выбранной попытки.
 */
export function newerUnfinishedAttemptKind(
  row: NewerUnfinishedAttemptRow
): NewerUnfinishedAttemptKind | null {
  if (
    row.status !== 'in_progress'
    || (row.result_status !== 'finished' && row.result_status !== 'pending_review')
  ) {
    return null
  }
  const selectedId = row.attempt_id ?? null
  const latestId = row.live_attempt_id ?? null
  const distinctAttempts = selectedId != null && latestId != null && selectedId !== latestId
  if (row.is_finished === false && !distinctAttempts) {
    return null
  }
  if (row.latest_is_live_only === true) {
    return 'live_only'
  }
  if (
    row.latest_stat_eligible === true
    || row.latest_is_draft === true
    || row.latest_attempt_mode === 'trainer'
  ) {
    return 'trainer_draft'
  }
  if (row.latest_is_live_only === false || row.latest_stat_eligible === false) {
    return null
  }
  return null
}

export interface NewerUnfinishedAttemptNotice {
  kind: NewerUnfinishedAttemptKind
  label: string
  title: string
  tone: 'warning' | 'neutral'
}

export function newerUnfinishedAttemptNotice(
  row: NewerUnfinishedAttemptRow
): NewerUnfinishedAttemptNotice | null {
  const kind = newerUnfinishedAttemptKind(row)
  if (kind === 'live_only') {
    return {
      kind,
      label: 'Есть новая live-попытка (не в зачёте)',
      title: 'Есть более новая незавершённая проверочная/станция КЕГЭ: она не входит в итоговый результат',
      tone: 'warning'
    }
  }
  if (kind === 'trainer_draft') {
    return {
      kind,
      label: 'Есть более новая незавершённая попытка (учтена)',
      title: 'Есть более новый черновик тренажёра: он учтён в статистике как тренировочное наблюдение, хотя попытка не завершена',
      tone: 'neutral'
    }
  }
  return null
}

export function modeFilterLabel(mode: AnalyticsModeFilter | string | null | undefined): string {
  if (mode === 'control') return 'Контрольные (проверочная и станция КЕГЭ)'
  if (mode === 'exam') return 'Проверочная'
  if (mode === 'simulation') return 'Станция КЕГЭ'
  if (mode === 'trainer') return 'Тренажёр'
  if (mode === 'all') return 'Все режимы'
  return mode ?? '—'
}

export function periodLabel(dateFrom: string | null | undefined, dateTo: string | null | undefined): string {
  if (!dateFrom && !dateTo) {
    return 'За всё время'
  }
  if (dateFrom && dateTo) {
    return `с ${dateFrom} по ${dateTo}`
  }
  if (dateFrom) {
    return `с ${dateFrom}`
  }
  return `по ${dateTo}`
}

/** Реальная попытка: непустой id, агрегат best_by_task никогда не даёт ссылку. */
export function isRealAttemptId(value: string | null | undefined): value is string {
  if (typeof value !== 'string') {
    return false
  }
  const trimmed = value.trim()
  return trimmed.length > 0 && trimmed !== 'null' && trimmed !== 'undefined'
}

export function resolveCellAttemptId(
  cell: Pick<VariantOverviewCell, 'attempt_id'> | null | undefined,
  bestByTask: boolean
): string | null {
  if (bestByTask) {
    return null
  }
  const attemptId = cell?.attempt_id
  return isRealAttemptId(attemptId) ? attemptId : null
}

/** Сложность: от проблемных заданий к успешным, без оценки — в начале. */
export function sortTasksByDifficulty(tasks: VariantOverviewTask[]): VariantOverviewTask[] {
  return [...tasks].sort((a, b) => {
    const left = a.raw_score_percent
    const right = b.raw_score_percent
    if (left == null && right == null) return a.order - b.order
    if (left == null) return -1
    if (right == null) return 1
    if (left === right) return a.order - b.order
    return left - right
  })
}

export interface FunnelStepDisplay {
  key: keyof VariantOverviewFunnel
  label: string
  hint: string
  count: number
  total: number
  percent: number | null
}

export function displayFunnel(
  funnel: VariantOverviewFunnel,
  mode?: AnalyticsModeFilter | string | null
): FunnelStepDisplay[] {
  const definitions: Array<{
    key: keyof VariantOverviewFunnel
    label: string
    hint: string
  }> = [
    { key: 'assigned', label: 'Назначено', hint: 'Строки учеников в выбранном срезе' },
    { key: 'started', label: 'Приступили', hint: 'Есть текущая или завершённая попытка' },
    { key: 'in_progress', label: 'В процессе', hint: 'Последняя попытка ещё не завершена (live)' },
    { key: 'finished', label: 'Завершили', hint: 'Есть физически завершённый результат' },
    { key: 'trainer_drafts', label: 'Черновики тренажёра', hint: 'Незавершённые trainer-попытки — учтены в статистике' },
    { key: 'live', label: 'Live-only (не в зачёте)', hint: 'Незавершённые проверочная/станция КЕГЭ — не входят в итоговые метрики' },
    { key: 'stat_eligible', label: 'В статистике', hint: `Stat-eligible: ${statEligibleModeLabel(mode)} (знаменатель метрик)` },
    { key: 'pending_review', label: 'Ожидают проверки', hint: 'Stat-eligible строки с ответами на проверке (отдельно, не ошибка)' },
    { key: 'reviewed', label: 'Проверено', hint: 'Stat-eligible строки без ответов на проверке' }
  ]
  return definitions.map(({ key, label, hint }) => {
    const step = funnel[key]
    const total = step.total ?? 0
    const count = step.count ?? 0
    return {
      key,
      label,
      hint,
      count,
      total,
      percent: total > 0 ? Math.round((count / total) * 1000) / 10 : null
    }
  })
}

export function reviewQueueLink(
  testTemplateId: number | null | undefined,
  studentId: string
): { path: string, query: Record<string, string> } {
  const query: Record<string, string> = {
    student_id: studentId,
    review_state: 'active'
  }
  if (testTemplateId != null) {
    query.test_template_id = String(testTemplateId)
  }
  return { path: '/dashboard/reviews', query }
}
