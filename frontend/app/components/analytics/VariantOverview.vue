<script setup lang="ts">
import { computed, ref } from 'vue'
import type { ChartData } from 'chart.js'
import type {
  VariantOverviewCell,
  VariantOverviewMatrixStudent,
  VariantOverviewMatrixTask,
  VariantOverviewResponse,
  VariantOverviewStudent,
  VariantOverviewTask
} from '~/types/api'

import {
  CHART_COLORS,
  barChartOptions,
  formatMinutes,
  formatPercent
} from '~/utils/charts'
import { formatDateTime } from '~/utils/datetime'
import {
  attemptCountsCaption,
  attemptDurationMinutes,
  attemptStatKind,
  attemptStatusColor,
  attemptStatusLabel,
  attemptStatusTitle,
  resolveAttemptCounts
} from '~/utils/attemptStats'
import {
  BEST_BY_TASK_HINT,
  BEST_BY_TASK_LABEL,
  attemptRuleLabel,
  cellDisplayStatus,
  cellStatusClass,
  cellStatusLabel,
  cellStatusTextClass,
  displayFunnel,
  isRealAttemptId,
  modeFilterLabel,
  newerUnfinishedAttemptNotice,
  overviewModeLabel,
  periodLabel,
  resolveCellAttemptId,
  reviewQueueLink,
  rowStatusColor,
  rowStatusLabel,
  statEligibleIncludesTrainerDrafts,
  statEligibleModeLabel
} from '~/utils/analyticsOverview'
import {
  parseSortOption,
  sortByPreference,
  sortOptionValue
} from '~/utils/presentationSort'
import { useSortPreference } from '~/composables/useSortPreference'

export type VariantOverviewView = 'overview' | 'tasks'

const props = withDefaults(defineProps<{
  overview: VariantOverviewResponse
  showCriteriaAction?: boolean
  /** Представление компонента: «Обзор» (матрица+графики+ученики) или «Задания». */
  view?: VariantOverviewView
}>(), {
  showCriteriaAction: false,
  view: 'overview'
})

const isTasksView = computed(() => props.view === 'tasks')

const emit = defineEmits<{
  (e: 'open-attempt', payload: { attemptId: string, username: string }): void
  (e: 'open-review' | 'open-criteria' | 'open-student', payload: { student_id: string, username: string }): void
  (e: 'update:page', value: number): void
}>()

const distributionScale = ref<'primary' | 'test'>('primary')

const statEligibleLabel = computed(() =>
  statEligibleModeLabel(props.overview.context.mode)
)
const distributionEmptyDescription = computed(() =>
  statEligibleIncludesTrainerDrafts(props.overview.context.mode)
    ? 'Гистограмма появится после первой завершённой попытки или черновика тренажёра в выбранном срезе.'
    : 'Гистограмма появится после первой завершённой попытки в выбранном срезе.'
)
const funnelSteps = computed(() =>
  displayFunnel(props.overview.funnel, props.overview.context.mode)
)
// Presentation-only сортировка: порядок номеров варианта по умолчанию,
// «—» всегда в конце, равных порядок естественный. Предпочтения хранятся
// отдельно для каждого представления/виджета.
type DifficultySortField = 'number' | 'raw_score_percent'
type PendingSortField = 'number' | 'pending_count'
type TasksTableSortField = 'number' | 'raw_score_percent' | 'mastery_percent'

const difficultyOverviewSort = useSortPreference<DifficultySortField>(
  'analytics:v1:overview:difficulty-chart',
  ['number', 'raw_score_percent'],
  { field: 'number', direction: 'asc' }
)
const difficultyTasksSort = useSortPreference<DifficultySortField>(
  'analytics:v1:tasks:difficulty-chart',
  ['number', 'raw_score_percent'],
  { field: 'number', direction: 'asc' }
)
const pendingSort = useSortPreference<PendingSortField>(
  'analytics:v1:overview:pending-chart',
  ['number', 'pending_count'],
  { field: 'pending_count', direction: 'desc' }
)
const tasksTableSort = useSortPreference<TasksTableSortField>(
  'analytics:v1:tasks:metrics-table',
  ['number', 'raw_score_percent', 'mastery_percent'],
  { field: 'number', direction: 'asc' }
)

const difficultySort = computed(() =>
  isTasksView.value ? difficultyTasksSort.value : difficultyOverviewSort.value
)

const DIFFICULTY_SORT_OPTIONS = [
  { label: 'По номеру', value: 'number:asc' },
  { label: 'По значению ↑', value: 'raw_score_percent:asc' },
  { label: 'По значению ↓', value: 'raw_score_percent:desc' }
]
const PENDING_SORT_OPTIONS = [
  { label: 'По номеру', value: 'number:asc' },
  { label: 'По значению ↑', value: 'pending_count:asc' },
  { label: 'По значению ↓', value: 'pending_count:desc' }
]
const TASKS_TABLE_SORT_OPTIONS = [
  { label: 'По номеру', value: 'number:asc' },
  { label: 'По значению ↑', value: 'raw_score_percent:asc' },
  { label: 'По значению ↓', value: 'raw_score_percent:desc' },
  { label: 'По mastery ↑', value: 'mastery_percent:asc' },
  { label: 'По mastery ↓', value: 'mastery_percent:desc' }
]

function setDifficultySort(value: string) {
  const next = parseSortOption<DifficultySortField>(
    value,
    ['number', 'raw_score_percent'],
    { field: 'number', direction: 'asc' }
  )
  if (isTasksView.value) {
    difficultyTasksSort.value = next
  } else {
    difficultyOverviewSort.value = next
  }
}

function setPendingSort(value: string) {
  pendingSort.value = parseSortOption<PendingSortField>(
    value,
    ['number', 'pending_count'],
    { field: 'pending_count', direction: 'desc' }
  )
}

function setTasksTableSort(value: string) {
  tasksTableSort.value = parseSortOption<TasksTableSortField>(
    value,
    ['number', 'raw_score_percent', 'mastery_percent'],
    { field: 'number', direction: 'asc' }
  )
}

const taskSortGetters = {
  number: (task: VariantOverviewTask) => task.order,
  raw_score_percent: (task: VariantOverviewTask) => task.raw_score_percent,
  mastery_percent: (task: VariantOverviewTask) => task.mastery_percent,
  pending_count: (task: VariantOverviewTask) => task.pending_count
}

const difficultyTasks = computed(() =>
  sortByPreference(props.overview.tasks, difficultySort.value, taskSortGetters)
)
const tasksSorted = computed(() =>
  sortByPreference(props.overview.tasks, tasksTableSort.value, taskSortGetters)
)
const pendingTasks = computed(() =>
  sortByPreference(
    props.overview.tasks.filter(task => task.pending_count > 0),
    pendingSort.value,
    taskSortGetters
  )
)
const pendingAnswersCount = computed(() =>
  pendingTasks.value.reduce((sum, task) => sum + task.pending_count, 0)
)

const hasTestDistribution = computed(() => (props.overview.distribution.test?.length ?? 0) > 0)
const effectiveDistributionScale = computed<'primary' | 'test'>(() =>
  distributionScale.value === 'test' && hasTestDistribution.value ? 'test' : 'primary'
)
const distributionBuckets = computed(() =>
  effectiveDistributionScale.value === 'test'
    ? props.overview.distribution.test
    : props.overview.distribution.primary
)

const difficultyData = computed<ChartData<'bar'>>(() => ({
  labels: difficultyTasks.value.map(task => String(task.order)),
  datasets: [{
    label: 'Сырой % набранных баллов',
    data: difficultyTasks.value.map(task => task.raw_score_percent),
    backgroundColor: difficultyTasks.value.map((task) => {
      const value = task.raw_score_percent
      if (value == null) return CHART_COLORS.mutedSoft
      if (value >= 70) return CHART_COLORS.successSoft
      if (value >= 40) return CHART_COLORS.warningSoft
      return CHART_COLORS.errorSoft
    }),
    borderRadius: 4,
    maxBarThickness: 28
  }]
}))

const pendingData = computed<ChartData<'bar'>>(() => ({
  labels: pendingTasks.value.map(task => String(task.order)),
  datasets: [{
    label: 'Ответов на проверке',
    data: pendingTasks.value.map(task => task.pending_count),
    backgroundColor: CHART_COLORS.purple,
    borderRadius: 4,
    maxBarThickness: 28
  }]
}))

const distributionData = computed<ChartData<'bar'>>(() => ({
  labels: distributionBuckets.value.map(item => item.bucket),
  datasets: [{
    label: 'Результатов',
    data: distributionBuckets.value.map(item => item.count),
    backgroundColor: effectiveDistributionScale.value === 'test'
      ? CHART_COLORS.purpleSoft
      : CHART_COLORS.primarySoft,
    borderColor: effectiveDistributionScale.value === 'test'
      ? CHART_COLORS.purple
      : CHART_COLORS.primary,
    borderWidth: 1,
    borderRadius: 4,
    maxBarThickness: 30
  }]
}))

const totalPages = computed(() => Math.max(1, props.overview.pagination.total_pages))

const scopeCaption = computed(() => {
  const context = props.overview.context
  const rule = props.overview.best_by_task
    ? BEST_BY_TASK_LABEL
    : `Правило попыток: ${attemptRuleLabel(props.overview.attempt_rule, context.mode)}`
  return [
    `Режим: ${modeFilterLabel(context.mode)}`,
    `Период: ${periodLabel(context.date_from, context.date_to)}`,
    rule
  ].join(' · ')
})

const denominatorCaption = computed(() => {
  const denominator = props.overview.denominator
  const periodAttempts = denominator.period_attempts_count ?? denominator.attempts_count
  const selectedAttempts = denominator.selected_attempts_count ?? denominator.attempts_count
  const parts = [
    `назначений: ${denominator.assignments_count}`,
    `строк в срезе: ${denominator.students_count}`,
    `попыток в срезе: ${periodAttempts}`,
    `выбрано попыток: ${selectedAttempts}`,
    `строк после фильтра: ${denominator.rows_count}`
  ]
  if (denominator.metrics_rows_count != null) {
    parts.push(`строк в расчёте метрик: ${denominator.metrics_rows_count}`)
  }
  if (denominator.attempts_all_time_count != null) {
    parts.push(`попыток всего за время: ${denominator.attempts_all_time_count}`)
  }
  const counts = resolveAttemptCounts(denominator)
  if (counts.finished != null) {
    parts.push(`завершено: ${counts.finished}`)
  }
  if (counts.trainerDrafts != null) {
    parts.push(`черновиков тренажёра: ${counts.trainerDrafts}`)
  }
  if (counts.liveOnly != null) {
    parts.push(`не в зачёте: ${counts.liveOnly}`)
  }
  if (counts.statEligible != null) {
    parts.push(`в статистике: ${counts.statEligible}`)
  }
  return parts.join(' · ')
})

const sampleCaption = computed(() => `${scopeCaption.value} · ${denominatorCaption.value}`)

const modeCaption = computed(() => overviewModeLabel(
  props.overview.best_by_task,
  props.overview.attempt_rule,
  props.overview.context.mode
))

function formatScore(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return '—'
  }
  return Number.isInteger(value)
    ? String(value)
    : value.toLocaleString('ru-RU', { maximumFractionDigits: 2 })
}

function rowMaxScore(row: VariantOverviewStudent): number {
  return row.graded_max_score ?? row.max_score
}

function rowResultTitle(row: VariantOverviewStudent): string {
  const gradedMax = row.graded_max_score
  if (gradedMax != null && gradedMax !== row.max_score) {
    return `Оценённый максимум: ${formatScore(gradedMax)}; максимум варианта: ${formatScore(row.max_score)}`
  }
  return 'Набранные баллы / максимум варианта'
}

function rowAttemptsTitle(row: VariantOverviewStudent): string {
  const periodAttempts = row.period_attempts_count ?? row.attempts_count
  const selectedAttempts = row.selected_attempts_count ?? row.attempts_count
  const parts = [
    `Попыток в выбранном срезе: ${periodAttempts}`,
    `выбрано в расчёт строки: ${selectedAttempts}`
  ]
  const breakdown = attemptCountsCaption(row)
  if (breakdown) {
    parts.push(breakdown)
  }
  if (row.all_time_attempts_count != null && row.all_time_attempts_count !== periodAttempts) {
    parts.push(`всего за всё время: ${row.all_time_attempts_count}`)
  }
  return parts.join('; ')
}

function rowCountsTitle(row: VariantOverviewStudent | VariantOverviewMatrixStudent): string {
  const caption = attemptCountsCaption(row)
  if (caption) {
    return caption
  }
  return rowAttemptsTitle(row as VariantOverviewStudent)
}

function rowAttemptBadge(row: VariantOverviewStudent | VariantOverviewMatrixStudent) {
  // «На проверке» — отдельный pending-статус, не смешиваем с «Завершена».
  if (row.status === 'pending_review' || row.result_status === 'pending_review') {
    return null
  }
  const kind = attemptStatKind({
    is_finished: row.is_finished,
    is_draft: row.is_draft,
    is_live_only: row.is_live_only,
    stat_eligible: row.stat_eligible,
    status: row.status
  })
  if (kind === 'none') {
    return null
  }
  return {
    kind,
    label: attemptStatusLabel({
      is_finished: row.is_finished,
      is_draft: row.is_draft,
      is_live_only: row.is_live_only,
      stat_eligible: row.stat_eligible,
      status: row.status
    }),
    color: attemptStatusColor({
      is_finished: row.is_finished,
      is_draft: row.is_draft,
      is_live_only: row.is_live_only,
      stat_eligible: row.stat_eligible,
      status: row.status
    }),
    title: attemptStatusTitle({
      is_finished: row.is_finished,
      is_draft: row.is_draft,
      is_live_only: row.is_live_only,
      stat_eligible: row.stat_eligible,
      status: row.status
    })
  }
}

function newerAttemptNotice(row: VariantOverviewStudent | VariantOverviewMatrixStudent) {
  return newerUnfinishedAttemptNotice(row)
}

function rowDurationMinutes(row: VariantOverviewStudent): number | null {
  return attemptDurationMinutes(row.execution_time_minutes, row.is_finished)
}

function rowDurationTitle(row: VariantOverviewStudent): string {
  if (row.status === 'not_started') {
    return 'Попытка не начата'
  }
  if (!row.is_finished) {
    const kind = attemptStatKind({
      is_finished: row.is_finished,
      is_draft: row.is_draft,
      is_live_only: row.is_live_only,
      stat_eligible: row.stat_eligible,
      status: row.status
    })
    // В best_by_task выбранная попытка отсутствует (is_draft=false), поэтому
    // trainer-черновик определяем по stat_eligible и метаданным latest-попытки.
    const trainerDraft = kind === 'trainer_draft'
      || (
        !row.is_live_only
        && row.latest_is_live_only !== true
        && (
          row.stat_eligible === true
          || row.latest_stat_eligible === true
          || row.latest_attempt_mode === 'trainer'
        )
      )
    return trainerDraft
      ? 'Черновик тренажёра: длительность только по завершённым попыткам'
      : 'Незавершённая проверочная: длительность только по завершённым попыткам'
  }
  return 'Длительность = finished_at − started_at (только завершённые попытки)'
}

function matrixCells(rowKey: string): Record<string, VariantOverviewCell> {
  return props.overview.matrix.cells?.[rowKey] ?? {}
}

function matrixCell(row: VariantOverviewMatrixStudent, task: VariantOverviewMatrixTask): VariantOverviewCell | null {
  return matrixCells(row.row_key)[String(task.order)] ?? null
}

function displayStatus(
  row: VariantOverviewMatrixStudent,
  cell: VariantOverviewCell | null
) {
  return cellDisplayStatus(cell?.status, row.status)
}

function cellShortLabel(cell: VariantOverviewCell | null, status: ReturnType<typeof cellDisplayStatus>): string {
  if (cell?.points != null) {
    return `${formatScore(cell.points)}/${formatScore(cell.max_points)}`
  }
  if (status === 'на_проверке') {
    return '…'
  }
  return '—'
}

function cellTitle(
  row: VariantOverviewMatrixStudent,
  task: VariantOverviewMatrixTask,
  cell: VariantOverviewCell | null
): string {
  const parts = [
    `Задание ${task.order} (№${task.number}): ${cellStatusLabel(displayStatus(row, cell))}`
  ]
  if (cell?.points != null) {
    parts.push(`${formatScore(cell.points)}/${formatScore(cell.max_points)} б.`)
  }
  if (cell?.answer) {
    parts.push(`Ответ: ${cell.answer}`)
  }
  if (task.correct_answer?.trim()) {
    parts.push(`Верный ответ: ${task.correct_answer.trim()}`)
  }
  if (cell?.answered_at) {
    parts.push(`Время ответа: ${formatDateTime(cell.answered_at)}`)
  }
  if (props.overview.best_by_task) {
    parts.push(BEST_BY_TASK_LABEL)
  }
  return parts.join(' · ')
}

function isPendingCell(cell: VariantOverviewCell | null): boolean {
  return cell?.status === 'на_проверке'
}

function cellClickableId(cell: VariantOverviewCell | null): string | null {
  return resolveCellAttemptId(cell, props.overview.best_by_task)
}

/** Переход по ячейке: pending-ячейка ведёт в очередь проверки даже без attempt_id. */
function cellActionable(cell: VariantOverviewCell | null): boolean {
  return isPendingCell(cell) || cellClickableId(cell) != null
}

/** data-атрибут реальной попытки только для разбора, не для перехода в проверку. */
function cellAttemptDataId(cell: VariantOverviewCell | null): string | null {
  return isPendingCell(cell) ? null : cellClickableId(cell)
}

function cellAriaLabel(
  row: VariantOverviewMatrixStudent,
  task: VariantOverviewMatrixTask,
  cell: VariantOverviewCell | null
): string {
  const status = cellStatusLabel(displayStatus(row, cell))
  const title = cellTitle(row, task, cell)
  if (!cellActionable(cell)) {
    return `${title}. ${status}. Переход недоступен`
  }
  const action = isPendingCell(cell)
    ? 'Открыть очередь проверки'
    : 'Открыть разбор попытки'
  return `${title}. ${status}. ${action}`
}

function canOpenReviewRow(row: VariantOverviewStudent): boolean {
  return (row.pending_count ?? 0) > 0 || row.result_status === 'pending_review'
}

/** Подпись группы строки: в срезе «без группы» не показываем группу назначения как членство. */
function rowGroupLabel(row: { group_name: string | null, assignment_group_id?: number | null }): string {
  if (row.group_name) {
    return row.group_name
  }
  if (props.overview.context.without_group && row.assignment_group_id != null) {
    return `Без группы · назначение группы #${row.assignment_group_id}`
  }
  return 'Без группы'
}

function rowGroupTitle(row: { group_name: string | null, assignment_group_id?: number | null }): string | undefined {
  if (!row.group_name && props.overview.context.without_group && row.assignment_group_id != null) {
    return `Ученик не состоит в группе назначения #${row.assignment_group_id}; показан в срезе «Без группы»`
  }
  return undefined
}

function overviewStudentForRow(rowKey: string): VariantOverviewStudent | undefined {
  return props.overview.students.find(item => item.row_key === rowKey)
}

function matrixStudentGroupLabel(row: VariantOverviewMatrixStudent): string {
  const fallback = overviewStudentForRow(row.row_key)
  return rowGroupLabel({
    group_name: row.group_name,
    assignment_group_id: row.assignment_group_id ?? fallback?.assignment_group_id
  })
}

function matrixRowGroupTitle(row: VariantOverviewMatrixStudent): string | undefined {
  const fallback = overviewStudentForRow(row.row_key)
  return rowGroupTitle({
    group_name: row.group_name,
    assignment_group_id: row.assignment_group_id ?? fallback?.assignment_group_id
  })
}

function activateCell(
  row: VariantOverviewMatrixStudent,
  task: VariantOverviewMatrixTask,
  cell: VariantOverviewCell | null
) {
  if (isPendingCell(cell)) {
    emit('open-review', { student_id: row.student_id, username: row.username })
    return
  }
  const attemptId = cellClickableId(cell)
  if (!attemptId) {
    return
  }
  emit('open-attempt', { attemptId, username: row.username })
}

function openAttempt(row: VariantOverviewStudent) {
  if (!isRealAttemptId(row.attempt_id)) {
    return
  }
  emit('open-attempt', { attemptId: row.attempt_id, username: row.username })
}

function openCriteria(row: VariantOverviewStudent) {
  emit('open-criteria', { student_id: row.student_id, username: row.username })
}

function openStudent(row: VariantOverviewStudent) {
  emit('open-student', { student_id: row.student_id, username: row.username })
}

function reviewLink(row: VariantOverviewStudent) {
  return reviewQueueLink(props.overview.test_template_id, row.student_id)
}

function emitPage(nextPage: number) {
  if (nextPage < 1 || nextPage > totalPages.value || nextPage === props.overview.pagination.page) {
    return
  }
  emit('update:page', nextPage)
}
</script>

<template>
  <div class="space-y-6">
    <UAlert
      v-if="overview.best_by_task"
      color="warning"
      variant="subtle"
      icon="i-lucide-layers"
      :title="BEST_BY_TASK_LABEL"
      :description="BEST_BY_TASK_HINT"
    />

    <UCard>
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <h2 class="text-lg font-semibold text-highlighted">
              Воронка
            </h2>
          </div>
          <UBadge
            :label="modeCaption"
            :color="overview.best_by_task ? 'warning' : 'neutral'"
            variant="subtle"
            :icon="overview.best_by_task ? 'i-lucide-layers' : 'i-lucide-list-filter'"
          />
        </div>
      </template>

      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-5">
        <div
          v-for="step in funnelSteps"
          :key="step.key"
          class="rounded-lg border border-default p-3"
          :data-funnel-step="step.key"
        >
          <p class="text-2xl font-semibold text-highlighted">
            {{ step.count }}<span class="text-base font-normal text-muted"> / {{ step.total }}</span>
          </p>
          <p class="text-sm font-medium text-toned">
            {{ step.label }}
          </p>
          <p class="mt-1 text-xs text-muted">
            {{ step.hint }}{{ step.percent != null ? ` · ${step.percent}%` : '' }}
          </p>
        </div>
      </div>
    </UCard>

    <UCard v-if="!isTasksView">
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <h2 class="text-lg font-semibold text-highlighted">
              Ученики × задания
            </h2>
          </div>
          <div class="flex flex-wrap items-center gap-3 text-xs text-muted">
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs border border-dashed border-default" /> не начинал
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs bg-elevated border border-default" /> нет ответа
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs bg-error/40" /> неверно
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs bg-warning/40" /> частично
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs bg-success/40" /> верно
            </span>
            <span class="inline-flex items-center gap-1.5">
              <span class="size-3 rounded-xs bg-info/40" /> на проверке
            </span>
          </div>
        </div>
      </template>

      <div
        v-if="!overview.matrix.students.length"
        class="py-10 text-center"
      >
        <UIcon
          name="i-lucide-users"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ overview.denominator.students_count > 0
            ? 'Под фильтр не попал ни один ученик'
            : 'В выбранном срезе нет учеников' }}
        </p>
        <p class="mt-1 text-sm text-muted">
          Измените область, статус, период или правило попыток.
        </p>
      </div>

      <div
        v-else
        class="overflow-x-auto"
      >
        <table class="w-full border-separate border-spacing-0 text-sm">
          <caption class="sr-only">
            Матрица учеников и заданий варианта
          </caption>
          <thead>
            <tr>
              <th
                scope="col"
                class="sticky left-0 z-10 bg-default px-3 py-2 text-left font-medium text-muted whitespace-nowrap"
              >
                Ученик
              </th>
              <th
                v-for="task in overview.matrix.tasks"
                :key="task.order"
                scope="col"
                class="px-1 py-2 text-center text-xs font-medium text-muted"
                :title="`Задание ${task.order} (№${task.number}), максимум ${task.max_points} б.`"
              >
                {{ task.order }}
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in overview.matrix.students"
              :key="row.row_key"
              :data-row-key="row.row_key"
            >
              <th
                scope="row"
                class="sticky left-0 z-10 bg-default px-3 py-2 text-left font-normal whitespace-nowrap"
              >
                <p class="font-medium text-highlighted">
                  {{ row.username }}
                  <span
                    v-if="row.total_tasks_count != null"
                    class="matrix-row-score ml-1 text-xs font-normal text-muted"
                    :title="`Решено ${row.solved_count ?? 0} из ${row.total_tasks_count} заданий`"
                  >{{ row.solved_count ?? 0 }}/{{ row.total_tasks_count }}</span>
                </p>
                <p
                  class="text-xs text-muted"
                  :title="matrixRowGroupTitle(row)"
                >
                  {{ matrixStudentGroupLabel(row) }}{{ overview.best_by_task ? ' · сводный максимум' : '' }}
                </p>
                <UBadge
                  :label="rowStatusLabel(row.status)"
                  :color="rowStatusColor(row.status)"
                  variant="subtle"
                  size="xs"
                  class="mt-1"
                />
                <UBadge
                  v-if="rowAttemptBadge(row)"
                  :label="rowAttemptBadge(row)?.label"
                  :color="rowAttemptBadge(row)?.color ?? 'neutral'"
                  variant="subtle"
                  size="xs"
                  class="mt-1"
                  :title="rowAttemptBadge(row)?.title"
                />
                <span
                  v-if="newerAttemptNotice(row)"
                  class="mt-0.5 block text-[10px]"
                  :class="newerAttemptNotice(row)?.tone === 'warning' ? 'text-warning' : 'text-muted'"
                  :title="newerAttemptNotice(row)?.title"
                >
                  {{ newerAttemptNotice(row)?.label }}
                </span>
                <span
                  v-if="row.result_status && row.result_status !== row.status"
                  class="mt-0.5 block text-[10px] text-muted"
                >
                  Результат: {{ rowStatusLabel(row.result_status) }}
                </span>
                <span
                  v-if="attemptCountsCaption(row)"
                  class="mt-0.5 block max-w-44 text-[10px] text-muted"
                  :title="rowCountsTitle(row)"
                >
                  {{ attemptCountsCaption(row) }}
                </span>
              </th>
              <td
                v-for="task in overview.matrix.tasks"
                :key="task.order"
                class="px-1 py-2 text-center"
              >
                <button
                  v-if="cellActionable(matrixCell(row, task))"
                  type="button"
                  class="matrix-cell matrix-cell--clickable inline-flex min-w-12 cursor-pointer items-center justify-center rounded px-1.5 py-1 text-[11px] font-medium transition hover:ring-2 hover:ring-primary/50 focus:outline-none focus-visible:outline-none focus:ring-2 focus-visible:ring-2 focus:ring-primary focus-visible:ring-primary"
                  :class="cellStatusClass(displayStatus(row, matrixCell(row, task)))"
                  :title="cellTitle(row, task, matrixCell(row, task))"
                  :aria-label="cellAriaLabel(row, task, matrixCell(row, task))"
                  :data-cell-attempt-id="cellAttemptDataId(matrixCell(row, task)) ?? undefined"
                  @click="activateCell(row, task, matrixCell(row, task))"
                >
                  <span>{{ cellShortLabel(matrixCell(row, task), displayStatus(row, matrixCell(row, task))) }}</span>
                  <span class="sr-only">: {{ cellStatusLabel(displayStatus(row, matrixCell(row, task))) }}</span>
                </button>
                <span
                  v-else
                  class="matrix-cell inline-flex min-w-12 items-center justify-center rounded px-1.5 py-1 text-[11px] font-medium"
                  :class="[cellStatusClass(displayStatus(row, matrixCell(row, task))), cellStatusTextClass(displayStatus(row, matrixCell(row, task)))]"
                  :title="cellTitle(row, task, matrixCell(row, task))"
                  :data-cell-status="displayStatus(row, matrixCell(row, task))"
                >
                  <span>{{ cellShortLabel(matrixCell(row, task), displayStatus(row, matrixCell(row, task))) }}</span>
                  <span class="sr-only">: {{ cellStatusLabel(displayStatus(row, matrixCell(row, task))) }}</span>
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>

    <section class="space-y-3">
      <div class="grid gap-4 lg:grid-cols-2">
        <AnalyticsChartCard
          v-if="overview.tasks.length"
          title="Сложность заданий"
          subtitle="Сырой процент набранных баллов; «на проверке» не входит в знаменатель."
          icon="i-lucide-chart-bar-big"
        >
          <div class="mb-3 flex justify-end">
            <AnalyticsSortControl
              :model-value="sortOptionValue(difficultySort)"
              :options="DIFFICULTY_SORT_OPTIONS"
              aria-label="Сортировка сложности заданий"
              @update:model-value="setDifficultySort"
            />
          </div>
          <AnalyticsBarChart
            :data="difficultyData"
            :options="barChartOptions({ maxY: 100, integerTicks: false, showLegend: false })"
            :height="300"
          />
        </AnalyticsChartCard>
        <UAlert
          v-else
          color="neutral"
          variant="subtle"
          icon="i-lucide-chart-bar-big"
          title="В варианте нет заданий"
          description="Добавьте задания в вариант, чтобы увидеть сложность."
        />

        <AnalyticsChartCard
          v-if="!isTasksView && pendingTasks.length"
          title="Ожидают проверки"
          :subtitle="`На проверке: ${pendingAnswersCount} ответов по ${pendingTasks.length} заданиям.`"
          icon="i-lucide-clipboard-clock"
        >
          <div class="mb-3 flex justify-end">
            <AnalyticsSortControl
              :model-value="sortOptionValue(pendingSort)"
              :options="PENDING_SORT_OPTIONS"
              aria-label="Сортировка ожидающих проверки заданий"
              @update:model-value="setPendingSort"
            />
          </div>
          <AnalyticsBarChart
            :data="pendingData"
            :options="barChartOptions({ integerTicks: true, showLegend: false })"
            :height="300"
          />
        </AnalyticsChartCard>
        <UAlert
          v-else-if="!isTasksView"
          color="neutral"
          variant="subtle"
          icon="i-lucide-clipboard-check"
          title="Ответов на проверке нет"
          description="Все оценённые ответы уже проверены; блок появится, если появятся работы на ручной проверке."
        />

        <AnalyticsChartCard
          v-if="!isTasksView && distributionBuckets.length"
          title="Распределение результатов"
          :subtitle="`Учитываемых в статистике результатов (${statEligibleLabel}): ${overview.distribution.total_finished}. Шкала: ${effectiveDistributionScale === 'test' ? 'тестовый балл' : 'первичный балл'}.`"
          icon="i-lucide-chart-column"
        >
          <template #actions>
            <div class="inline-flex rounded-lg border border-default p-0.5">
              <UButton
                label="Первичный"
                size="xs"
                :color="effectiveDistributionScale === 'primary' ? 'primary' : 'neutral'"
                :variant="effectiveDistributionScale === 'primary' ? 'soft' : 'ghost'"
                @click="distributionScale = 'primary'"
              />
              <UButton
                label="Тестовый"
                size="xs"
                :disabled="!hasTestDistribution"
                :color="effectiveDistributionScale === 'test' ? 'primary' : 'neutral'"
                :variant="effectiveDistributionScale === 'test' ? 'soft' : 'ghost'"
                @click="distributionScale = 'test'"
              />
            </div>
          </template>
          <AnalyticsBarChart
            :data="distributionData"
            :options="barChartOptions({ integerTicks: true, showLegend: false })"
            :height="270"
          />
        </AnalyticsChartCard>
        <UAlert
          v-else-if="!isTasksView"
          color="neutral"
          variant="subtle"
          icon="i-lucide-chart-column"
          title="Нет учитываемых в статистике результатов"
          :description="distributionEmptyDescription"
        />
      </div>
    </section>

    <UCard v-if="isTasksView">
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Показатели по заданиям
            </h2>
          </div>
          <AnalyticsSortControl
            :model-value="sortOptionValue(tasksTableSort)"
            :options="TASKS_TABLE_SORT_OPTIONS"
            aria-label="Сортировка показателей по заданиям"
            @update:model-value="setTasksTableSort"
          />
        </div>
      </template>

      <div
        v-if="!tasksSorted.length"
        class="py-6 text-center text-sm text-muted"
      >
        Заданий нет.
      </div>
      <div
        v-else
        class="overflow-x-auto"
      >
        <table class="w-full text-sm">
          <thead>
            <tr class="text-muted">
              <th class="px-2 py-2 text-left font-medium">
                Задание
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Сырой балл
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Сырой %
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Верно
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Частично
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Неверно
              </th>
              <th class="px-2 py-2 text-right font-medium">
                Нет ответа
              </th>
              <th class="px-2 py-2 text-right font-medium">
                На проверке
              </th>
              <th
                class="px-2 py-2 text-right font-medium"
                title="Оценка владения (mastery) рассчитывается отдельно от сырого процента; baseline — по всем доступным ученикам предмета в тех же режиме, периоде и правиле попыток"
              >
                Mastery (отдельно)
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="task in tasksSorted"
              :key="task.order"
              class="border-t border-default"
            >
              <td class="px-2 py-2 whitespace-nowrap">
                <span class="font-medium text-highlighted">{{ task.order }}</span>
                <span class="text-muted"> · №{{ task.number }}</span>
              </td>
              <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                {{ formatScore(task.earned_points) }}/{{ formatScore(task.max_points_total) }}
              </td>
              <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                {{ formatPercent(task.raw_score_percent) }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ task.correct_count }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ task.partial_count }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ task.incorrect_count }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ task.no_answer_count }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ task.pending_count }}
              </td>
              <td class="px-2 py-2 text-right font-mono whitespace-nowrap text-muted">
                {{ formatPercent(task.mastery_percent) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>

    <UCard v-if="!isTasksView">
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Ученики
            </h2>
          </div>
          <UBadge
            :label="modeCaption"
            :color="overview.best_by_task ? 'warning' : 'neutral'"
            variant="subtle"
          />
        </div>
      </template>

      <div
        v-if="!overview.students.length"
        class="py-10 text-center"
      >
        <UIcon
          name="i-lucide-user-search"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ overview.denominator.students_count > 0
            ? 'Под фильтр не попал ни один ученик'
            : 'В выбранном срезе нет учеников' }}
        </p>
        <p class="mt-1 text-sm text-muted">
          Измените область, статус, период или правило попыток.
        </p>
      </div>

      <div
        v-else
        class="overflow-x-auto"
      >
        <table class="w-full text-sm">
          <thead>
            <tr class="text-muted">
              <th class="px-3 py-2 text-left font-medium whitespace-nowrap">
                Ученик
              </th>
              <th class="px-3 py-2 text-right font-medium whitespace-nowrap">
                Результат
              </th>
              <th class="px-3 py-2 text-right font-medium whitespace-nowrap">
                Сырой %
              </th>
              <th class="px-3 py-2 text-right font-medium whitespace-nowrap">
                Тест
              </th>
              <th
                class="px-3 py-2 text-right font-medium whitespace-nowrap"
                title="Длительность = finished_at − started_at; только для завершённых попыток"
              >
                Длительность
              </th>
              <th class="px-3 py-2 text-right font-medium whitespace-nowrap">
                Попыток
              </th>
              <th
                class="px-3 py-2 text-right font-medium whitespace-nowrap"
                :title="`Учитывается в статистике: ${statEligibleLabel}; незавершённые проверочные не учитываются`"
              >
                Учитывается в статистике
              </th>
              <th class="px-3 py-2 text-left font-medium whitespace-nowrap">
                Статус
              </th>
              <th class="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in overview.students"
              :key="row.row_key"
              :data-row-key="row.row_key"
              class="border-t border-default"
            >
              <td class="px-3 py-2 whitespace-nowrap">
                <p class="font-medium text-highlighted">
                  {{ row.username }}
                </p>
                <p
                  class="text-xs text-muted"
                  :title="rowGroupTitle(row)"
                >
                  {{ rowGroupLabel(row) }}{{ overview.best_by_task ? ' · сводный максимум' : '' }}
                </p>
              </td>
              <td
                class="px-3 py-2 text-right font-mono whitespace-nowrap"
                :title="rowResultTitle(row)"
              >
                {{ row.score != null ? `${formatScore(row.score)}/${formatScore(rowMaxScore(row))}` : '—' }}
              </td>
              <td class="px-3 py-2 text-right font-mono whitespace-nowrap">
                {{ formatPercent(row.raw_score_percent) }}
              </td>
              <td class="px-3 py-2 text-right font-mono whitespace-nowrap">
                {{ row.test_score ?? '—' }}
              </td>
              <td
                class="px-3 py-2 text-right text-muted whitespace-nowrap"
                :title="rowDurationTitle(row)"
              >
                {{ formatMinutes(rowDurationMinutes(row)) }}
              </td>
              <td
                class="px-3 py-2 text-right font-mono"
                :title="rowAttemptsTitle(row)"
              >
                <span>{{ row.attempts_count }}</span>
                <span
                  v-if="attemptCountsCaption(row)"
                  class="mt-0.5 block text-[10px] font-sans text-muted"
                >
                  {{ attemptCountsCaption(row) }}
                </span>
              </td>
              <td
                class="px-3 py-2 text-right font-mono"
                :title="rowCountsTitle(row)"
              >
                {{ row.stat_eligible_attempts_count ?? row.stat_eligible_count ?? '—' }}
              </td>
              <td class="px-3 py-2 whitespace-nowrap">
                <UBadge
                  :label="rowStatusLabel(row.status)"
                  :color="rowStatusColor(row.status)"
                  variant="subtle"
                />
                <UBadge
                  v-if="rowAttemptBadge(row)"
                  :label="rowAttemptBadge(row)?.label"
                  :color="rowAttemptBadge(row)?.color ?? 'neutral'"
                  variant="subtle"
                  class="mt-1"
                  :title="rowAttemptBadge(row)?.title"
                />
                <span
                  v-if="newerAttemptNotice(row)"
                  class="mt-0.5 block text-[10px]"
                  :class="newerAttemptNotice(row)?.tone === 'warning' ? 'text-warning' : 'text-muted'"
                  :title="newerAttemptNotice(row)?.title"
                >
                  {{ newerAttemptNotice(row)?.label }}
                </span>
                <span
                  v-if="row.result_status && row.result_status !== row.status"
                  class="mt-0.5 block text-[10px] text-muted"
                >
                  Результат: {{ rowStatusLabel(row.result_status) }}
                </span>
                <span
                  v-if="row.pending_count && row.pending_count > 0"
                  class="mt-0.5 block text-[10px] text-muted"
                >
                  На проверке: {{ row.pending_count }}
                </span>
              </td>
              <td class="px-3 py-2 text-right">
                <div class="flex flex-wrap items-center justify-end gap-1">
                  <UButton
                    v-if="showCriteriaAction"
                    label="Критерии"
                    icon="i-lucide-list-checks"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    @click="openCriteria(row)"
                  />
                  <UButton
                    icon="i-lucide-chart-line"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    aria-label="Успеваемость ученика"
                    title="Успеваемость ученика"
                    @click="openStudent(row)"
                  />
                  <UButton
                    v-if="isRealAttemptId(row.attempt_id)"
                    label="Разбор"
                    icon="i-lucide-search"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    @click="openAttempt(row)"
                  />
                  <UButton
                    v-else
                    label="Разбор"
                    icon="i-lucide-search"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    disabled
                    title="Нет отдельной попытки для перехода"
                  />
                  <UButton
                    v-if="canOpenReviewRow(row)"
                    label="Проверить"
                    icon="i-lucide-clipboard-check"
                    color="primary"
                    variant="ghost"
                    size="xs"
                    :to="reviewLink(row)"
                    :title="overview.best_by_task ? 'Очередь проверки по ученику' : undefined"
                  />
                  <UButton
                    v-else
                    label="Проверить"
                    icon="i-lucide-clipboard-check"
                    color="primary"
                    variant="ghost"
                    size="xs"
                    disabled
                    title="Нет работ на проверке"
                  />
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-default pt-3 text-xs text-muted">
        <span>
          Строк: {{ overview.pagination.total_rows }} ·
          Страница {{ overview.pagination.page }} из {{ totalPages }} ·
          На странице: {{ overview.pagination.page_size }}
        </span>
        <div class="flex flex-wrap items-center gap-2">
          <UButton
            label="Назад"
            icon="i-lucide-chevron-left"
            color="neutral"
            variant="outline"
            size="xs"
            :disabled="overview.pagination.page <= 1"
            @click="emitPage(overview.pagination.page - 1)"
          />
          <UButton
            label="Вперёд"
            icon="i-lucide-chevron-right"
            trailing
            color="neutral"
            variant="outline"
            size="xs"
            :disabled="overview.pagination.page >= totalPages"
            @click="emitPage(overview.pagination.page + 1)"
          />
        </div>
      </div>
    </UCard>

    <UCollapsible>
      <UButton
        label="Как рассчитаны показатели"
        icon="i-lucide-info"
        color="neutral"
        variant="ghost"
        trailing-icon="i-lucide-chevron-down"
        aria-label="Как рассчитаны показатели"
      />
      <template #content>
        <div class="space-y-2 rounded-xl border border-default p-4 text-sm text-muted">
          <p>
            Воронка считается по полному срезу до фильтра статуса; показатели заданий, mastery и распределение — по учитываемым в статистике строкам после фильтра
            ({{ overview.denominator.metrics_rows_count ?? overview.denominator.rows_count }}):
            попытки — {{ statEligibleLabel }}; незавершённые проверочные не учитываются в статистике и в метрики не входят.
            «На проверке» остаётся отдельным статусом.
          </p>
          <p>{{ sampleCaption }}</p>
          <p>
            Сырой процент и mastery показаны раздельно и не смешиваются. «На проверке» показывается отдельно и не входит в сырой процент.
          </p>
          <p>
            Длительность считается только для физически завершённых попыток (finished_at − started_at).
            В статистику входят попытки: {{ statEligibleLabel }}; незавершённые проверочные не учитываются.
          </p>
        </div>
      </template>
    </UCollapsible>
  </div>
</template>
