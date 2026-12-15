<script setup lang="ts">
import { computed, watch } from 'vue'
import type { ChartData, ChartOptions, TooltipItem } from 'chart.js'
import type {
  AssignmentResponse,
  DynamicsAttemptPoint,
  GroupResponse,
  Subject
} from '~/types/api'

import { useAnalyticsApi } from '~/composables/useAnalyticsApi'
import { useAnalyticsDynamics } from '~/composables/useAnalyticsDynamics'
import {
  MODE_FILTER_OPTIONS,
  assignmentMatchesMode,
  attemptRuleHint,
  attemptRuleLabel,
  attemptRuleOptions,
  isRealAttemptId,
  modeFilterLabel,
  periodLabel,
  statEligibleIncludesTrainerDrafts,
  statEligibleModeLabel
} from '~/utils/analyticsOverview'
import {
  DYNAMICS_ALL_OPTION,
  DYNAMICS_GRANULARITY_OPTIONS,
  DYNAMICS_SCOPE_OPTIONS,
  attemptDrilldown,
  dynamicsAssignmentTargetApplies,
  dynamicsFiltersForAssignment,
  dynamicsGranularityLabel,
  dynamicsPointDurationMinutes,
  dynamicsPointMoment,
  dynamicsPointStatusColor,
  dynamicsPointStatusLabel,
  dynamicsSampleCaption,
  groupAttemptSeries,
  groupSeriesCaption,
  groupSeriesScopeCaption,
  seriesLabel,
  sortAttemptsNewestFirst
} from '~/utils/analyticsDynamics'
import { CHART_COLORS, formatMinutes, formatPercent, lineChartOptions } from '~/utils/charts'
import { formatDateTime, parseUtc } from '~/utils/datetime'

/**
 * Вкладка «Динамика» аналитики (ТЗ №3, этап 2).
 *
 * Контракт — `GET /api/v1/analytics/dynamics`. Одна точка линии — одна настоящая
 * завершённая попытка (`attempt_id`); пересдачи одного варианта одного ученика
 * объединены в серию `(student, subject, test_template)` и различаются датами, а
 * `assignment_id` сохраняется в каждой точке. Групповой агрегат приходит с backend
 * (`group_series`) и считается по показателям учеников — с числом учеников и
 * знаменателем, без усреднения сырых ответов. Срез Этапа 1 не затрагивается.
 */
const props = withDefaults(defineProps<{
  subjects: Subject[]
  groups: GroupResponse[]
  assignments: AssignmentResponse[]
  students: Array<{ student_id: string, username: string }>
  /** Назначение из deep-link (?assignment=…): сразу открываем его динамику. */
  initialAssignmentId?: number | null
}>(), {
  initialAssignmentId: null
})

const emit = defineEmits<{
  (e: 'open-attempt', payload: { attemptId: string, username: string }): void
}>()

const {
  filters,
  data,
  loading,
  errorMessage,
  refreshErrorMessage,
  hintMessage,
  load,
  retry,
  resetFilters
} = useAnalyticsDynamics({ api: useAnalyticsApi() })

// --- Справочники фильтров ---

const subjectItems = computed(() =>
  props.subjects.map(subject => ({ value: subject.code, label: subject.name }))
)

const studentItems = computed(() =>
  props.students.map(student => ({ value: student.student_id, label: student.username }))
)

const groupItems = computed(() =>
  props.groups.map(group => ({ value: String(group.id), label: group.name }))
)

const subjectAssignments = computed(() =>
  props.assignments.filter(assignment =>
    assignment.subject === filters.subject
    && assignmentMatchesMode(assignment.mode, filters.mode)
  )
)

const variantItems = computed(() => {
  const seen = new Map<string, { value: string, label: string }>()
  for (const assignment of subjectAssignments.value) {
    const key = String(assignment.test_template_id)
    if (!seen.has(key)) {
      seen.set(key, {
        value: key,
        label: assignment.variant_title ?? `Вариант #${assignment.test_template_id}`
      })
    }
  }
  return [...seen.values()].sort((a, b) => a.label.localeCompare(b.label))
})

const assignmentItems = computed(() =>
  subjectAssignments.value
    .filter(assignment =>
      !filters.variantId || String(assignment.test_template_id) === filters.variantId
    )
    .filter(assignment => dynamicsAssignmentTargetApplies(
      assignment,
      filters.scope,
      filters.groupId,
      filters.studentId
    ))
    .map((assignment) => {
      const target = assignment.group_id != null
        ? assignment.group_name ?? `Группа #${assignment.group_id}`
        : assignment.student_username ?? assignment.student_id ?? 'Ученик'
      return { value: String(assignment.id), label: `${target} · назначение #${assignment.id}` }
    })
    .sort((a, b) => a.label.localeCompare(b.label))
)

const variantSelectItems = computed(() => [
  { value: DYNAMICS_ALL_OPTION, label: 'Все варианты предмета' },
  ...variantItems.value
])

const assignmentSelectItems = computed(() => [
  { value: DYNAMICS_ALL_OPTION, label: 'Все назначения' },
  ...assignmentItems.value
])

const attemptRuleSelectItems = computed(() => attemptRuleOptions(filters.mode))
const attemptRuleModeHint = computed(() => attemptRuleHint(filters.mode))

function toFilterValue(value: string | undefined): string {
  return !value || value === DYNAMICS_ALL_OPTION ? '' : value
}

// В USelectMenu нельзя использовать `value: ''`: «Все» представлено sentinel,
// а в состоянии фильтров и параметрах запроса ему соответствует отсутствие фильтра.
const variantIdModel = computed({
  get: () => filters.variantId || DYNAMICS_ALL_OPTION,
  set: (value: string | undefined) => {
    filters.variantId = toFilterValue(value)
  }
})

const assignmentIdModel = computed({
  get: () => filters.assignmentId || DYNAMICS_ALL_OPTION,
  set: (value: string | undefined) => {
    filters.assignmentId = toFilterValue(value)
  }
})

// Зависимые фильтры сбрасываются синхронно: иначе уходит запрос с чужим
// вариантом или назначением, не относящимся к выбранной цели.
let applyingInitialAssignment = false

watch(() => filters.subject, () => {
  filters.variantId = ''
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

watch(() => filters.variantId, () => {
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

watch(() => filters.mode, () => {
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

watch(() => filters.scope, () => {
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

watch(() => filters.groupId, () => {
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

watch(() => filters.studentId, () => {
  if (!applyingInitialAssignment) {
    filters.assignmentId = ''
  }
}, { flush: 'sync' })

let initialAssignmentApplied = false

watch([() => props.assignments, () => props.subjects], () => {
  if (!initialAssignmentApplied && props.initialAssignmentId != null) {
    const assignment = props.assignments.find(item => item.id === props.initialAssignmentId)
    if (assignment) {
      initialAssignmentApplied = true
      applyingInitialAssignment = true
      try {
        Object.assign(filters, dynamicsFiltersForAssignment(assignment, filters.subject))
      } finally {
        applyingInitialAssignment = false
      }
      return
    }
  }
  if (!filters.subject && props.subjects.length) {
    filters.subject = props.subjects[0]!.code
  }
}, { immediate: true })

// --- Данные ответа (фактический контракт /analytics/dynamics) ---

const context = computed(() => data.value?.context ?? null)
const effectiveMode = computed(() => context.value?.mode ?? filters.mode)
const statEligibleLabel = computed(() => statEligibleModeLabel(effectiveMode.value))
const statEligibleIncludesDrafts = computed(() =>
  statEligibleIncludesTrainerDrafts(effectiveMode.value)
)
const attemptsTableCaption = computed(() =>
  statEligibleIncludesDrafts.value
    ? 'Завершённые попытки и черновики тренажёра среза динамики с переходом в разбор.'
    : 'Завершённые попытки среза динамики с переходом в разбор.'
)
const denominator = computed(() => data.value?.denominator ?? null)
const attempts = computed(() => data.value?.attempts ?? [])
const series = computed(() => groupAttemptSeries(attempts.value))
const groupSeries = computed(() => data.value?.group_series ?? null)
const groupSeriesRows = computed(() => groupSeries.value?.series ?? [])
const groupTimeSeries = computed(() => data.value?.group_time_series ?? [])
const heatmap = computed(() => data.value?.task_heatmap ?? null)

const isGroupScope = computed(() => filters.scope === 'group')

/** Фактическая гранулярность ответа; до загрузки — выбранная в фильтре. */
const effectiveGranularity = computed(() =>
  context.value?.period_granularity ?? filters.periodGranularity
)

/** Кого считаем: подпись области приходит в `group_series.title`. */
const scopeTitle = computed(() => {
  if (groupSeries.value?.title) {
    return groupSeries.value.title
  }
  if (isGroupScope.value) {
    return props.groups.find(group => String(group.id) === filters.groupId)?.name ?? null
  }
  return props.students.find(student => student.student_id === filters.studentId)?.username ?? null
})

const sampleCaption = computed(() => dynamicsSampleCaption(scopeTitle.value, denominator.value))
const groupSeriesScope = computed(() => groupSeriesScopeCaption(groupSeries.value))

const filterCaption = computed(() => {
  const source = context.value
  if (!source) {
    return ''
  }
  const parts = [
    `Период: ${periodLabel(source.date_from, source.date_to)}`,
    `Режим: ${modeFilterLabel(source.mode)}`,
    `Правило попыток: ${attemptRuleLabel(source.attempt_rule, source.mode)}`,
    `Область: ${isGroupScope.value ? 'группа' : 'ученик'}`
  ]
  if (isGroupScope.value) {
    parts.push(
      `Гранулярность периодов: ${dynamicsGranularityLabel(source.period_granularity ?? filters.periodGranularity)}`
    )
  }
  return parts.join(' · ')
})

const attemptsTable = computed(() => sortAttemptsNewestFirst(attempts.value))

const hasChartData = computed(() => series.value.length > 0)

// --- Линия динамики ---

/** Подпись по оси X: дата и время завершения попытки в локальной зоне. */
function axisLabel(value: string | null | undefined): string {
  const date = parseUtc(value)
  if (!date) {
    return '—'
  }
  return date.toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit'
  })
}

const attemptById = computed(() => {
  const map = new Map<string, DynamicsAttemptPoint>()
  for (const point of attempts.value) {
    map.set(point.attempt_id, point)
  }
  return map
})

interface DynamicsChartColumn {
  timestamp: string
  /** `attempt_id` точки каждой серии в колонке; `null` — у серии нет точки. */
  attemptIds: Array<string | null>
}

/**
 * Колонки оси X: общий момент завершения остаётся одной меткой для разных
 * серий, а несколько попыток одной серии с одинаковым `finished_at` получают
 * отдельные слоты с тем же временем — ни одна точка не теряется.
 */
const chartColumns = computed<DynamicsChartColumn[]>(() => {
  const byTimestamp = new Map<string, Map<number, DynamicsAttemptPoint[]>>()
  series.value.forEach((group, seriesIndex) => {
    for (const point of group.points) {
      const timestamp = dynamicsPointMoment(point)
      let bySeries = byTimestamp.get(timestamp)
      if (!bySeries) {
        bySeries = new Map()
        byTimestamp.set(timestamp, bySeries)
      }
      const list = bySeries.get(seriesIndex)
      if (list) {
        list.push(point)
      } else {
        bySeries.set(seriesIndex, [point])
      }
    }
  })

  const columns: DynamicsChartColumn[] = []
  const timestamps = [...byTimestamp.keys()].sort((a, b) => a.localeCompare(b))
  for (const timestamp of timestamps) {
    const bySeries = byTimestamp.get(timestamp)
    if (!bySeries) {
      continue
    }
    let maxSlots = 1
    for (const list of bySeries.values()) {
      maxSlots = Math.max(maxSlots, list.length)
    }
    for (let slot = 0; slot < maxSlots; slot += 1) {
      columns.push({
        timestamp,
        attemptIds: series.value.map((_, seriesIndex) => {
          const list = bySeries.get(seriesIndex)
          return list?.[slot]?.attempt_id ?? null
        })
      })
    }
  }
  return columns
})

const SERIES_COLORS = [
  CHART_COLORS.primary,
  CHART_COLORS.success,
  CHART_COLORS.warning,
  CHART_COLORS.purple,
  CHART_COLORS.teal,
  CHART_COLORS.error
]

function seriesColor(index: number): string {
  return SERIES_COLORS[index % SERIES_COLORS.length] ?? CHART_COLORS.primary
}

const chartData = computed<ChartData<'line'>>(() => ({
  labels: chartColumns.value.map(column => axisLabel(column.timestamp)),
  datasets: series.value.map((group, index) => ({
    label: seriesLabel(group, isGroupScope.value || series.value.length > 1),
    data: chartColumns.value.map((column) => {
      const attemptId = column.attemptIds[index]
      const point = attemptId ? attemptById.value.get(attemptId) : undefined
      return point ? point.raw_score_percent : null
    }),
    borderColor: seriesColor(index),
    backgroundColor: seriesColor(index),
    tension: 0.25,
    spanGaps: true,
    pointRadius: 4,
    pointHoverRadius: 6
  }))
}))

/** Попытка по координатам графика: точное совпадение по `attempt_id`, иначе null. */
function attemptAt(datasetIndex: number, dataIndex: number): DynamicsAttemptPoint | null {
  const column = chartColumns.value[dataIndex]
  const attemptId = column?.attemptIds[datasetIndex]
  if (!attemptId) {
    return null
  }
  return attemptById.value.get(attemptId) ?? null
}

function openAttempt(point: DynamicsAttemptPoint): void {
  const attemptId = attemptDrilldown(point)
  if (!attemptId) {
    return
  }
  emit('open-attempt', {
    attemptId,
    username: point.username || point.student_id
  })
}

function tooltipAfterLabel(item: TooltipItem<'line'>): string {
  const point = attemptAt(item.datasetIndex, item.dataIndex)
  if (!point) {
    return ''
  }
  const parts = [
    `${point.score}/${point.graded_max_score} балла`,
    dynamicsPointStatusLabel(point),
    `назначение #${point.assignment_id ?? '—'}`,
    point.selected_by_rule ? 'выбрана правилом' : 'вне выбранной попытки',
    formatDateTime(dynamicsPointMoment(point))
  ]
  if (point.pending_count > 0) {
    parts.push(`на проверке: ${point.pending_count}`)
  }
  return parts.join(' · ')
}

const chartOptions = computed<ChartOptions<'line'>>(() => {
  const base = lineChartOptions({
    showLegend: series.value.length > 1,
    maxY: 100
  })
  return {
    ...base,
    onClick: (_event, elements) => {
      const element = elements[0]
      if (!element) {
        return
      }
      const point = attemptAt(element.datasetIndex, element.index)
      if (point) {
        openAttempt(point)
      }
    },
    plugins: {
      ...base.plugins,
      tooltip: {
        ...base.plugins?.tooltip,
        callbacks: {
          afterLabel: tooltipAfterLabel
        }
      }
    }
  }
})

const chartSubtitle = computed(() => {
  const base = `Одна точка — одна stat-eligible попытка: ${statEligibleLabel.value};`
    + ' live-only проверочные/станция КЕГЭ в точки и баллы не входят; пересдачи одного варианта связаны в серию,'
    + ' клик по точке открывает разбор реальной попытки.'
  return `${base} Серий: ${series.value.length} · точек: ${attempts.value.length}. ${sampleCaption.value}`
})

function durationOf(point: DynamicsAttemptPoint): string {
  return formatMinutes(dynamicsPointDurationMinutes(point))
}

function durationTitle(point: DynamicsAttemptPoint): string {
  return (point.is_finished || point.finished_at != null)
    ? 'Длительность = finished_at − started_at (только завершённые попытки)'
    : 'Черновик тренажёра: длительность только по завершённым попыткам'
}

function studentBadgeTitle(student: { username: string, score: number, graded_max_score: number, raw_score_percent: number | null, pending_count: number }): string {
  return `${student.username}: ${student.score}/${student.graded_max_score}`
    + ` · ${formatPercent(student.raw_score_percent)}`
    + (student.pending_count > 0 ? ` · на проверке: ${student.pending_count}` : '')
}
</script>

<template>
  <div class="space-y-4">
    <UCard>
      <template #header>
        <div class="flex flex-wrap items-start justify-between gap-2">
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Динамика по времени
            </h2>
            <p class="mt-1 text-xs text-muted">
              Результаты ученика или группы по stat-eligible попыткам ({{ statEligibleLabel }});
              live-only проверочные/станция КЕГЭ учитываются отдельно и не входят в баллы; пересдачи и номера заданий не смешиваются.
            </p>
          </div>
          <div class="flex items-center gap-2">
            <UButton
              label="Обновить"
              icon="i-lucide-refresh-cw"
              color="neutral"
              variant="outline"
              size="sm"
              :loading="loading"
              @click="load()"
            />
            <UButton
              label="Сбросить фильтры"
              icon="i-lucide-undo-2"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="resetFilters"
            />
          </div>
        </div>
      </template>

      <div class="space-y-3">
        <div class="flex flex-wrap items-center gap-2">
          <span class="text-xs font-semibold uppercase tracking-wide text-muted">Область</span>
          <div class="inline-flex rounded-lg border border-default p-0.5">
            <UButton
              v-for="option in DYNAMICS_SCOPE_OPTIONS"
              :key="option.value"
              :label="option.label"
              size="xs"
              :color="filters.scope === option.value ? 'primary' : 'neutral'"
              :variant="filters.scope === option.value ? 'soft' : 'ghost'"
              :aria-pressed="filters.scope === option.value"
              @click="filters.scope = option.value"
            />
          </div>
          <span class="text-xs text-muted">
            Ученик и группа взаимоисключающие.
          </span>
        </div>

        <div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          <UFormField
            label="Предмет"
            class="w-full"
          >
            <select
              v-model="filters.subject"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Предмет динамики"
            >
              <option value="">
                Выберите предмет
              </option>
              <option
                v-for="item in subjectItems"
                :key="item.value"
                :value="item.value"
              >
                {{ item.label }}
              </option>
            </select>
          </UFormField>

          <UFormField
            v-if="filters.scope === 'student'"
            label="Ученик"
            class="w-full"
          >
            <USelectMenu
              v-model="filters.studentId"
              :items="studentItems"
              value-key="value"
              placeholder="Выберите ученика"
              icon="i-lucide-user"
              :search-input="{ placeholder: 'Логин ученика…', variant: 'none' }"
              :disabled="!studentItems.length"
              class="w-full"
            />
          </UFormField>

          <UFormField
            v-else
            label="Группа"
            class="w-full"
          >
            <USelectMenu
              v-model="filters.groupId"
              :items="[{ value: '0', label: 'Выберите группу' }, ...groupItems]"
              value-key="value"
              placeholder="Выберите группу"
              icon="i-lucide-users"
              :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
              :disabled="!groupItems.length"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Вариант (опционально)"
            class="w-full"
          >
            <USelectMenu
              v-model="variantIdModel"
              :items="variantSelectItems"
              value-key="value"
              placeholder="Все варианты предмета"
              icon="i-lucide-file-text"
              :search-input="{ placeholder: 'Название варианта…', variant: 'none' }"
              :disabled="!variantItems.length"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Назначение (опционально)"
            class="w-full"
          >
            <USelectMenu
              v-model="assignmentIdModel"
              :items="assignmentSelectItems"
              value-key="value"
              placeholder="Все назначения"
              icon="i-lucide-clipboard-list"
              :search-input="{ placeholder: 'Группа, ученик или номер…', variant: 'none' }"
              :disabled="!assignmentItems.length"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Режим"
            class="w-full"
          >
            <select
              v-model="filters.mode"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Режим попыток"
            >
              <option
                v-for="option in MODE_FILTER_OPTIONS"
                :key="option.value"
                :value="option.value"
              >
                {{ option.label }}
              </option>
            </select>
          </UFormField>

          <UFormField
            label="Правило попыток"
            class="w-full"
          >
            <select
              v-model="filters.attemptRule"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Правило выбора попыток"
            >
              <option
                v-for="option in attemptRuleSelectItems"
                :key="option.value"
                :value="option.value"
              >
                {{ option.label }}
              </option>
            </select>
            <p
              v-if="attemptRuleModeHint"
              class="mt-1 text-xs text-muted"
            >
              {{ attemptRuleModeHint }}
            </p>
          </UFormField>

          <UFormField
            v-if="filters.scope === 'group'"
            label="Гранулярность периодов"
            class="w-full"
          >
            <select
              v-model="filters.periodGranularity"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Гранулярность периодов группы"
            >
              <option
                v-for="option in DYNAMICS_GRANULARITY_OPTIONS"
                :key="option.value"
                :value="option.value"
              >
                {{ option.label }}
              </option>
            </select>
          </UFormField>

          <UFormField
            label="Период с"
            class="w-full"
          >
            <input
              v-model="filters.dateFrom"
              type="date"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Дата начала периода"
            >
          </UFormField>

          <UFormField
            label="Период по"
            class="w-full"
          >
            <input
              v-model="filters.dateTo"
              type="date"
              class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
              aria-label="Дата окончания периода"
            >
          </UFormField>
        </div>

        <p
          v-if="filterCaption"
          class="text-xs text-muted"
        >
          {{ filterCaption }}
        </p>
        <p
          v-if="sampleCaption"
          class="text-xs text-muted"
        >
          {{ sampleCaption }}
        </p>
      </div>
    </UCard>

    <UAlert
      v-if="hintMessage"
      color="neutral"
      variant="subtle"
      icon="i-lucide-info"
      role="status"
      :description="hintMessage"
    />

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: retry }]"
    />

    <UAlert
      v-if="refreshErrorMessage"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="status"
      title="Не удалось обновить динамику"
      :description="`Показаны последние загруженные данные. ${refreshErrorMessage}`"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'warning', variant: 'outline', onClick: () => load() }]"
    />

    <div
      v-if="loading"
      class="flex items-center justify-center py-12"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-6 animate-spin text-muted"
      />
      <span class="sr-only">Загрузка динамики</span>
    </div>

    <template v-else-if="!errorMessage && !hintMessage">
      <AnalyticsChartCard
        title="Линия результатов"
        :subtitle="chartSubtitle"
        icon="i-lucide-line-chart"
      >
        <AnalyticsLineChart
          v-if="hasChartData"
          :data="chartData"
          :options="chartOptions"
          :height="320"
        />
        <div
          v-else
          class="rounded-lg border border-dashed border-default px-4 py-10 text-center text-sm text-muted"
          role="status"
        >
          За выбранный период нет stat-eligible попыток ({{ statEligibleLabel }}). Проверьте период, режим и правило попыток.
        </div>
      </AnalyticsChartCard>

      <AnalyticsGroupTimeSeries
        v-if="isGroupScope"
        :points="groupTimeSeries"
        :granularity="effectiveGranularity"
        :mode="effectiveMode"
      />

      <UCard
        v-if="isGroupScope && groupSeriesRows.length"
        data-testid="dynamics-group-aggregate"
      >
        <template #header>
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Агрегат группы по вариантам
            </h2>
            <p class="mt-1 text-xs text-muted">
              Считается по показателям учеников: сырой процент — по сумме баллов выбранных попыток,
              средний по ученикам — когда каждый ученик весит одинаково. Знаменатель среднего — только
              ученики с оценёнными попытками (`students_count`); участники (`participants_count`)
              включают и учеников, у которых все выбранные попытки ещё на проверке. Сырые ответы не усредняются.
            </p>
            <p
              v-if="groupSeriesScope"
              class="mt-1 text-xs text-muted"
              data-testid="dynamics-group-series-scope"
            >
              {{ groupSeriesScope }}
            </p>
          </div>
        </template>
        <div class="space-y-4">
          <div class="overflow-x-auto">
            <table class="w-full text-sm">
              <caption class="sr-only">
                Агрегат группы по вариантам с числом учеников и знаменателем.
              </caption>
              <thead>
                <tr class="text-muted">
                  <th
                    scope="col"
                    class="px-2 py-2 text-left font-medium"
                  >
                    Вариант
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                    title="students_count — ученики с оценёнными попытками, знаменатель среднего по ученикам"
                  >
                    Ученики с оценкой (avg)
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                    title="participants_count — все ученики с выбранными попытками, включая только pending"
                  >
                    Участники
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                  >
                    Попыток
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                  >
                    Сырой балл
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                  >
                    Сырой % (сумма)
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                  >
                    Средний по ученикам
                  </th>
                  <th
                    scope="col"
                    class="px-2 py-2 text-right font-medium"
                  >
                    На проверке
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in groupSeriesRows"
                  :key="row.test_template_id"
                  class="border-t border-default"
                >
                  <th
                    scope="row"
                    class="px-2 py-2 text-left font-normal"
                  >
                    <span class="font-medium text-highlighted">
                      {{ row.variant_title ?? `Вариант #${row.test_template_id}` }}
                    </span>
                    <span class="block text-xs text-muted">{{ groupSeriesCaption(row) }}</span>
                  </th>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ row.students_count }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ row.participants_count ?? '—' }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ row.attempts_count }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                    {{ row.earned_points }}/{{ row.max_points_total }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ formatPercent(row.raw_score_percent) }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ formatPercent(row.avg_student_raw_score_percent) }}
                  </td>
                  <td class="px-2 py-2 text-right font-mono">
                    {{ row.pending_count }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <div
            v-for="row in groupSeriesRows"
            :key="`students-${row.test_template_id}`"
            class="rounded-lg border border-default px-3 py-2"
          >
            <p class="text-xs font-semibold uppercase tracking-wide text-muted">
              {{ row.variant_title ?? `Вариант #${row.test_template_id}` }} · ученики в агрегате
            </p>
            <div class="mt-1 flex flex-wrap gap-1">
              <UBadge
                v-for="student in row.students"
                :key="student.student_id"
                :label="`${student.username} · ${formatPercent(student.raw_score_percent)}`"
                color="neutral"
                variant="subtle"
                :title="studentBadgeTitle(student)"
              />
            </div>
          </div>
        </div>
      </UCard>

      <UCard v-if="series.length">
        <template #header>
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Серии попыток
            </h2>
            <p class="mt-1 text-xs text-muted">
              Серия = ученик + предмет + вариант: пересдачи из разных назначений в одной серии,
              назначение сохранено у каждой точки.
            </p>
          </div>
        </template>
        <ul class="space-y-2">
          <li
            v-for="group in series"
            :key="group.series_key"
            class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-default px-3 py-2"
          >
            <div class="min-w-0">
              <p class="text-sm font-medium text-highlighted">
                {{ seriesLabel(group, isGroupScope || series.length > 1) }}
              </p>
              <p class="text-xs text-muted">
                {{ group.points.length }} попыт. · назначения:
                {{ [...new Set(group.points.map(point => point.assignment_id))].map(id => `#${id ?? '—'}`).join(', ') }}
              </p>
            </div>
            <div class="flex flex-wrap items-center gap-1">
              <UBadge
                v-for="point in group.points"
                :key="point.attempt_id"
                :label="`${axisLabel(dynamicsPointMoment(point))} · ${formatPercent(point.raw_score_percent)}${point.is_finished || point.finished_at != null ? '' : ' · черновик'} `"
                :color="point.selected_by_rule && filters.attemptRule !== 'all' ? 'primary' : (dynamicsPointStatusColor(point) === 'success' ? 'neutral' : dynamicsPointStatusColor(point))"
                variant="subtle"
                :title="`${formatDateTime(dynamicsPointMoment(point))} · ${dynamicsPointStatusLabel(point)} · ${point.score}/${point.graded_max_score} · назначение #${point.assignment_id ?? '—'}`"
              />
            </div>
          </li>
        </ul>
      </UCard>

      <UCard>
        <template #header>
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Попытки среза
            </h2>
            <p class="mt-1 text-xs text-muted">
              Stat-eligible попытки ({{ statEligibleLabel }}) учтены в статистике; live-only
              проверочные/станция КЕГЭ сюда не входят. Длительность — только для завершённых.
              Каждая строка помнит назначение и открывается в разборе.
              {{ sampleCaption }}
            </p>
          </div>
        </template>

        <div
          v-if="!attemptsTable.length"
          class="py-6 text-center text-sm text-muted"
          role="status"
        >
          Stat-eligible попыток нет.
        </div>
        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full text-sm">
            <caption class="sr-only">
              {{ attemptsTableCaption }}
            </caption>
            <thead>
              <tr class="text-muted">
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Дата
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Статус
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Ученик
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Вариант
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Назначение
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-left font-medium"
                >
                  Режим
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  Балл
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  Сырой %
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  Длительность
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  На проверке
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  Правило
                </th>
                <th
                  scope="col"
                  class="px-2 py-2 text-right font-medium"
                >
                  Действие
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="point in attemptsTable"
                :key="point.attempt_id"
                class="border-t border-default"
              >
                <td class="px-2 py-2 whitespace-nowrap">
                  {{ formatDateTime(dynamicsPointMoment(point)) }}
                  <span
                    v-if="point.is_finished || point.finished_at != null"
                    class="block text-xs text-muted"
                  >завершена</span>
                  <span
                    v-else
                    class="block text-xs text-muted"
                  >начата (черновик)</span>
                </td>
                <td class="px-2 py-2 whitespace-nowrap">
                  <UBadge
                    :label="dynamicsPointStatusLabel(point)"
                    :color="dynamicsPointStatusColor(point)"
                    variant="subtle"
                  />
                </td>
                <td class="px-2 py-2">
                  {{ point.username || point.student_id }}
                </td>
                <td class="px-2 py-2">
                  {{ point.variant_title ?? `Вариант #${point.test_template_id}` }}
                </td>
                <td class="px-2 py-2 whitespace-nowrap text-muted">
                  #{{ point.assignment_id ?? '—' }}
                  <span
                    v-if="point.attempt_number != null"
                    class="block text-xs"
                  >попытка {{ point.attempt_number }}</span>
                </td>
                <td class="px-2 py-2">
                  {{ modeFilterLabel(point.mode) }}
                </td>
                <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                  {{ point.score }}/{{ point.graded_max_score }}
                </td>
                <td class="px-2 py-2 text-right font-mono">
                  {{ formatPercent(point.raw_score_percent) }}
                </td>
                <td
                  class="px-2 py-2 text-right font-mono whitespace-nowrap"
                  :title="durationTitle(point)"
                >
                  {{ durationOf(point) }}
                </td>
                <td class="px-2 py-2 text-right font-mono">
                  {{ point.pending_count }}
                </td>
                <td class="px-2 py-2 text-right">
                  <UBadge
                    v-if="point.selected_by_rule"
                    label="выбрана"
                    color="primary"
                    variant="subtle"
                  />
                  <span
                    v-else
                    class="text-xs text-muted"
                  >—</span>
                </td>
                <td class="px-2 py-2 text-right">
                  <UButton
                    v-if="isRealAttemptId(point.attempt_id)"
                    label="Разбор"
                    icon="i-lucide-arrow-up-right"
                    size="xs"
                    color="neutral"
                    variant="link"
                    :aria-label="`Разбор попытки ученика ${point.username || point.student_id}`"
                    @click="openAttempt(point)"
                  />
                  <span
                    v-else
                    class="text-xs text-muted"
                  >—</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </UCard>

      <UCard>
        <template #header>
          <div class="min-w-0">
            <h2 class="font-semibold text-highlighted">
              Номера заданий
            </h2>
            <p class="mt-1 text-xs text-muted">
              Строки различаются по предмету, варианту и заданию (ключ
              <code>{{ heatmap?.key_format ?? 'subject:test_template_id:task_id:position' }}</code>),
              поэтому одинаковые номера из разных вариантов не сливаются.
              Агрегат считается за выбранный период.
            </p>
          </div>
        </template>

        <AnalyticsTaskHeatmap
          :tasks="heatmap?.tasks ?? []"
          :graded-observations="heatmap?.graded_observations ?? 0"
          :pending-observations="heatmap?.pending_observations ?? 0"
        />
      </UCard>
    </template>
  </div>
</template>
