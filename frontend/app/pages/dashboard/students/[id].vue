<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  AttemptDetail,
  StudentAnalytics,
  StudentAnalyticsAttempt,
  StudentTaskStat,
  StudentTasksAnalytics,
  Subject
} from '~/types/api'

import {
  CHART_COLORS,
  barChartOptions,
  doughnutChartOptions,
  formatMinutes,
  lineChartOptions
} from '~/utils/charts'
import { parseUtc } from '~/utils/datetime'
import { subjectName } from '~/utils/subjects'

definePageMeta({ title: 'Ученик', roles: ['teacher', 'admin'] })

const route = useRoute()
const analyticsApi = useAnalyticsApi()
const attemptsApi = useAttemptsApi()
const subjectsApi = useSubjectsApi()
const toast = useToast()

const studentId = computed(() => String(route.params.id ?? ''))
const student = ref<StudentAnalytics | null>(null)
const taskStats = ref<StudentTasksAnalytics | null>(null)
const subjectCatalog = ref<Subject[]>([])
const loading = ref(false)
const errorMessage = ref('')
const selectedSubject = ref('all')
const chartsVisible = ref(false)
// Автообновление активной попытки во время контрольной: раз в 5 минут.
let refreshTimer: ReturnType<typeof setInterval> | null = null

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewTitle = ref('Разбор попытки')

const subjectCodes = computed(() => {
  const codes = new Set<string>()
  for (const attempt of student.value?.attempts ?? []) {
    if (attempt.subject) {
      codes.add(attempt.subject)
    }
  }
  for (const task of taskStats.value?.tasks ?? []) {
    codes.add(task.subject)
  }
  return [...codes].sort()
})

const subjectOptions = computed(() => [
  { value: 'all', label: 'Все предметы' },
  ...subjectCodes.value.map(code => ({
    value: code,
    label: subjectName(code, subjectCatalog.value)
  }))
])

const filteredAttempts = computed(() =>
  (student.value?.attempts ?? []).filter(
    attempt => selectedSubject.value === 'all' || attempt.subject === selectedSubject.value
  )
)

/** Попытки с баллом, по возрастанию даты — для линейного графика. */
const scoredAttempts = computed(() =>
  filteredAttempts.value
    .filter(attempt => attempt.finished_at && attempt.score != null)
    .slice()
    .sort((a, b) => (a.finished_at ?? '').localeCompare(b.finished_at ?? ''))
)

const filteredTasks = computed(() =>
  (taskStats.value?.tasks ?? []).filter(
    task => selectedSubject.value === 'all' || task.subject === selectedSubject.value
  )
)

const hasTestScores = computed(
  () => scoredAttempts.value.some(attempt => attempt.test_score != null)
)

function average(values: number[]): number | null {
  if (!values.length) {
    return null
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length
}

const averagePrimary = computed(() =>
  average(
    scoredAttempts.value
      .map(attempt => attempt.score)
      .filter((value): value is number => value != null)
  )
)

const averageTest = computed(() =>
  average(
    scoredAttempts.value
      .map(attempt => attempt.test_score)
      .filter((value): value is number => value != null)
  )
)

const averageDuration = computed(() =>
  average(
    scoredAttempts.value
      .map(attempt => attempt.execution_time_minutes)
      .filter((value): value is number => value != null)
  )
)

function scoreLabel(value: number | null): string {
  return value == null
    ? '—'
    : value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
}

const averagePrimaryLabel = computed(() => scoreLabel(averagePrimary.value))
const averageTestLabel = computed(() => scoreLabel(averageTest.value))
const averageDurationLabel = computed(() => formatMinutes(averageDuration.value))

const scoreTimelineData = computed<ChartData<'line'>>(() => {
  const datasets: ChartData<'line'>['datasets'] = [{
    label: 'Первичный балл',
    data: scoredAttempts.value.map(attempt => attempt.score),
    borderColor: CHART_COLORS.primary,
    backgroundColor: CHART_COLORS.primary,
    tension: 0.3,
    spanGaps: true,
    yAxisID: 'y'
  }]
  if (hasTestScores.value) {
    datasets.push({
      label: 'Тестовый балл',
      data: scoredAttempts.value.map(attempt => attempt.test_score),
      borderColor: CHART_COLORS.purple,
      backgroundColor: CHART_COLORS.purple,
      tension: 0.3,
      spanGaps: true,
      yAxisID: 'y1'
    })
  }
  return {
    labels: scoredAttempts.value.map((attempt) => {
      const date = parseUtc(attempt.finished_at)
      return date
        ? date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
        : '—'
    }),
    datasets
  }
})

function taskLabel(task: StudentTaskStat): string {
  const prefix = selectedSubject.value === 'all' && subjectCodes.value.length > 1
    ? `${subjectName(task.subject, subjectCatalog.value)}: `
    : ''
  return `${prefix}№${task.task_number}`
}

function percent(value: number, total: number): number {
  return total > 0 ? Math.round((value / total) * 1000) / 10 : 0
}

const taskScoreData = computed<ChartData<'bar'>>(() => ({
  labels: filteredTasks.value.map(taskLabel),
  datasets: [{
    label: '% от максимума',
    data: filteredTasks.value.map(task => task.score_ratio_percent),
    backgroundColor: filteredTasks.value.map((task) => {
      if (task.score_ratio_percent >= 70) {
        return CHART_COLORS.successSoft
      }
      if (task.score_ratio_percent >= 40) {
        return CHART_COLORS.warningSoft
      }
      return CHART_COLORS.errorSoft
    }),
    borderRadius: 4,
    maxBarThickness: 22
  }]
}))

const taskStatusData = computed<ChartData<'bar'>>(() => ({
  labels: filteredTasks.value.map(taskLabel),
  datasets: [
    {
      label: 'Верно',
      data: filteredTasks.value.map(task =>
        percent(task.correct_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.success,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'Частично',
      data: filteredTasks.value.map(task =>
        percent(task.partial_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.warning,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'Неверно',
      data: filteredTasks.value.map(task =>
        percent(task.incorrect_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.error,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'На проверке',
      data: filteredTasks.value.map(task =>
        percent(task.pending_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.purple,
      stack: 'tasks',
      maxBarThickness: 22
    }
  ]
}))

const taskChartHeight = computed(
  () => Math.max(250, filteredTasks.value.length * 30)
)

const solvedPieData = computed<ChartData<'doughnut'>>(() => {
  const totals = filteredTasks.value.reduce(
    (acc, task) => {
      acc.correct += task.correct_answers
      acc.partial += task.partial_answers
      acc.incorrect += task.incorrect_answers
      acc.pending += task.pending_answers
      return acc
    },
    { correct: 0, partial: 0, incorrect: 0, pending: 0 }
  )
  return {
    labels: ['Верно', 'Частично', 'Неверно', 'На проверке'],
    datasets: [{
      data: [totals.correct, totals.partial, totals.incorrect, totals.pending],
      backgroundColor: [
        CHART_COLORS.success,
        CHART_COLORS.warning,
        CHART_COLORS.error,
        CHART_COLORS.purple
      ],
      borderWidth: 0
    }]
  }
})

const hasSolvedData = computed(
  () => (taskStats.value?.tasks.length ?? 0) > 0
)

/** Есть ли данные хотя бы для одного графика по ученику. */
const hasChartData = computed(
  () => scoredAttempts.value.length > 0 || hasSolvedData.value
)

function toggleCharts() {
  chartsVisible.value = !chartsVisible.value
}

function showCharts() {
  chartsVisible.value = true
}

async function load(silent = false) {
  if (!studentId.value) {
    return
  }
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    const [studentData, tasksData] = await Promise.all([
      analyticsApi.student(studentId.value),
      analyticsApi.studentTasks(studentId.value)
    ])
    student.value = studentData
    taskStats.value = tasksData
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить данные ученика')
    student.value = null
    taskStats.value = null
  } finally {
    loading.value = false
  }
}

async function loadSubjects() {
  try {
    subjectCatalog.value = await subjectsApi.list()
  } catch {
    subjectCatalog.value = []
  }
}

async function openReview(attempt: StudentAnalyticsAttempt) {
  reviewTitle.value = attempt.variant_title
    ? `Разбор: ${attempt.variant_title}`
    : 'Разбор попытки'
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(attempt.attempt_id)
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить попытку',
      description: apiErrorMessage(err),
      color: 'error'
    })
    reviewOpen.value = false
  } finally {
    reviewLoading.value = false
  }
}

onMounted(() => {
  void loadSubjects()
  void load()
  refreshTimer = setInterval(() => {
    void load(true)
  }, 5 * 60 * 1000)
})

onBeforeUnmount(() => {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
})

watch(studentId, () => {
  selectedSubject.value = 'all'
  void load()
})
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
      <div class="space-y-3">
        <UButton
          label="К аналитике"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          size="xs"
          to="/dashboard/analytics?tab=students"
        />
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            {{ student?.username ?? 'Ученик' }}
          </h1>
          <p class="text-sm text-muted">
            Все попытки ученика, баллы по заданиям и разбор решений.
          </p>
        </div>
        <div
          v-if="student?.groups.length"
          class="flex flex-wrap items-center gap-2"
        >
          <UBadge
            v-for="group in student.groups"
            :key="group.id"
            :label="group.name"
            color="neutral"
            variant="subtle"
            icon="i-lucide-users"
          />
        </div>
      </div>

      <div class="flex flex-col gap-3 sm:flex-row sm:items-end">
        <UFormField
          v-if="subjectOptions.length > 2"
          label="Предмет"
          class="w-full sm:w-60"
        >
          <USelectMenu
            v-model="selectedSubject"
            :items="subjectOptions"
            value-key="value"
            icon="i-lucide-book-open"
            class="w-full"
          />
        </UFormField>
        <UButton
          label="Обновить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="soft"
          :loading="loading"
          @click="load()"
        />
        <UButton
          :label="chartsVisible ? 'Свернуть графики' : 'Показать графики'"
          :icon="chartsVisible ? 'i-lucide-chart-no-axes-column' : 'i-lucide-chart-column'"
          color="neutral"
          variant="ghost"
          @click="toggleCharts"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => load() }]"
    />

    <div
      v-if="loading"
      class="flex items-center justify-center py-16"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
    </div>

    <template v-else-if="!errorMessage && student">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ filteredAttempts.length }}
          </p>
          <p class="text-sm text-muted">
            Попыток
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ scoredAttempts.length }}
          </p>
          <p class="text-sm text-muted">
            Завершено с баллом
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averagePrimaryLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний первичный
          </p>
        </UCard>
        <UCard>
          <p
            class="text-3xl font-semibold"
            :class="averageTest == null ? 'text-muted' : 'text-primary'"
          >
            {{ averageTestLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний тестовый
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averageDurationLabel }}
          </p>
          <p class="text-sm text-muted">
            Среднее время
          </p>
        </UCard>
      </div>

      <section
        v-if="chartsVisible && hasChartData"
        class="space-y-3"
      >
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <h2 class="text-lg font-semibold text-highlighted">
            Графики
          </h2>
          <p class="text-xs text-muted">
            Первичный и тестовый баллы; полоса задания — доля от его максимума.
          </p>
        </div>

        <div class="grid gap-4 lg:grid-cols-2">
          <AnalyticsChartCard
            v-if="scoredAttempts.length"
            title="Баллы по попыткам"
            subtitle="Хронология завершённых попыток; тестовый балл — на правой оси."
            icon="i-lucide-chart-line"
            class="lg:col-span-2"
          >
            <AnalyticsLineChart
              :data="scoreTimelineData"
              :options="lineChartOptions({ dualAxis: hasTestScores, showLegend: true })"
              :height="280"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="filteredTasks.length"
            title="Баллы по заданиям"
            subtitle="Средний процент от максимума по каждому номеру."
            icon="i-lucide-chart-no-axes-column"
          >
            <AnalyticsBarChart
              :data="taskScoreData"
              :options="barChartOptions({ horizontal: true, maxY: 100, integerTicks: false, showLegend: false })"
              :height="taskChartHeight"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="filteredTasks.length"
            title="Как решал задания"
            subtitle="Доли верных, частичных, неверных ответов и ответов на проверке."
            icon="i-lucide-chart-bar-big"
          >
            <AnalyticsBarChart
              :data="taskStatusData"
              :options="barChartOptions({ horizontal: true, stacked: true, maxY: 100, integerTicks: false, showLegend: true })"
              :height="taskChartHeight"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="hasSolvedData"
            title="Итог по ответам"
            subtitle="Суммарно по всем заданиям за завершённые попытки."
            icon="i-lucide-pie-chart"
          >
            <AnalyticsDoughnutChart
              :data="solvedPieData"
              :options="doughnutChartOptions()"
              :height="270"
            />
          </AnalyticsChartCard>
        </div>
      </section>

      <UAlert
        v-else-if="hasChartData"
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Графики скрыты"
        description="Разверните графики, чтобы увидеть динамику баллов и разбор заданий."
        :actions="[{ label: 'Показать графики', icon: 'i-lucide-chart-column', onClick: showCharts }]"
      />

      <UAlert
        v-else
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Данных для графиков пока нет"
        description="Графики появятся после первой завершённой попытки ученика."
      />

      <UCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="font-semibold text-highlighted">
                Попытки
              </h2>
              <p class="text-sm text-muted">
                «Разбор» откроет ответы ученика по каждому заданию.
              </p>
            </div>
            <UBadge
              :label="`Показано: ${filteredAttempts.length}`"
              color="neutral"
              variant="subtle"
              icon="i-lucide-history"
            />
          </div>
        </template>

        <div
          v-if="!filteredAttempts.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-history"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Попыток нет
          </p>
          <p class="text-sm text-muted mt-1">
            {{ selectedSubject === 'all'
              ? 'Ученик ещё не приступал к вариантам.'
              : 'По выбранному предмету попыток нет.' }}
          </p>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Дата
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Вариант
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Предмет
                </th>
                <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                  Время
                </th>
                <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                  Балл
                </th>
                <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                  Тестовый
                </th>
                <th class="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="attempt in filteredAttempts"
                :key="attempt.attempt_id"
                class="border-t border-default"
              >
                <td class="px-3 py-2 text-muted whitespace-nowrap">
                  {{ formatDateTime(attempt.finished_at ?? attempt.started_at) }}
                </td>
                <td class="px-3 py-2 text-highlighted">
                  {{ attempt.variant_title ?? `Вариант #${attempt.test_template_id}` }}
                </td>
                <td class="px-3 py-2 text-muted whitespace-nowrap">
                  {{ attempt.subject ? subjectName(attempt.subject, subjectCatalog) : '—' }}
                </td>
                <td class="px-3 py-2 text-right text-muted whitespace-nowrap">
                  {{ formatMinutes(attempt.execution_time_minutes) }}
                </td>
                <td class="px-3 py-2 text-right font-mono text-toned whitespace-nowrap">
                  {{ attempt.score ?? '—' }}<span
                    v-if="attempt.max_score != null"
                    class="text-muted"
                  >/{{ attempt.max_score }}</span>
                </td>
                <td
                  class="px-3 py-2 text-right font-mono whitespace-nowrap"
                  :class="attempt.test_score == null ? 'text-muted' : 'text-toned'"
                >
                  {{ attempt.test_score ?? '—' }}
                </td>
                <td class="px-3 py-2 text-right">
                  <UButton
                    label="Разбор"
                    icon="i-lucide-search"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    :disabled="!attempt.finished_at"
                    @click="openReview(attempt)"
                  />
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </UCard>
    </template>

    <UModal
      v-model:open="reviewOpen"
      :title="reviewTitle"
      :ui="{ content: 'max-w-3xl max-h-[90vh] overflow-y-auto' }"
    >
      <template #body>
        <div
          v-if="reviewLoading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <AttemptReview
          v-else-if="review"
          :detail="review"
        />
        <p
          v-else
          class="py-8 text-center text-sm text-muted"
        >
          Не удалось загрузить попытку.
        </p>
      </template>
    </UModal>
  </div>
</template>
