<script setup lang="ts">
import type { StudentJournalAttendance, StudentJournalHomework, StudentPublicReport } from '~/types/api'
import { homeworkOnTimeCount, presentHomeworkStatus, presentJournalResult } from '~/utils/attemptStats'
import { formatDateTime } from '~/utils/datetime'
import { gradeColor } from '~/utils/gradeColor'
import { httpStatus } from '~/utils/httpRetry'
import { looksLikeHtml } from '~/utils/richText'

definePageMeta({ layout: false, title: 'Отчёт об успеваемости', public: true })
useHead({ meta: [{ name: 'robots', content: 'noindex, nofollow' }] })

const route = useRoute()
const api = usePublicStudentReportApi()
const report = ref<StudentPublicReport | null>(null)
const loading = ref(true)
const notFound = ref(false)
const rateLimited = ref(false)

function averageOf(values: Array<number | null | undefined>): number | null {
  const nums = values.filter((value): value is number => typeof value === 'number' && Number.isFinite(value))
  if (!nums.length) return null
  return nums.reduce((sum, value) => sum + value, 0) / nums.length
}

function formatMetric(value: number | null): string {
  if (value == null || !Number.isFinite(value)) return '—'
  const rounded = Math.round(value * 10) / 10
  return Number.isInteger(rounded) ? String(rounded) : rounded.toLocaleString('ru-RU', { minimumFractionDigits: 0, maximumFractionDigits: 1 })
}

function averageGrade(records?: StudentJournalAttendance[]): number | null {
  return averageOf((records ?? []).map(record => record.grade))
}

function deltaLabel(current: number | null, previous: number | null): string {
  if (current == null || previous == null) return 'нет данных'
  const delta = Math.round((current - previous) * 10) / 10
  if (Math.abs(delta) < 0.05) return '0'
  return `${delta > 0 ? '+' : ''}${formatMetric(delta)}`
}

function deltaColor(current: number | null, previous: number | null): 'success' | 'error' | 'neutral' {
  if (current == null || previous == null) return 'neutral'
  const delta = current - previous
  if (Math.abs(delta) < 0.05) return 'neutral'
  return delta > 0 ? 'success' : 'error'
}

function formatReportDate(value?: string | null): string {
  if (!value) return '—'
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const date = new Date(dateOnly ? `${value}T00:00:00` : value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
}

function attendanceLabel(value: string): string {
  return {
    present: 'Был',
    absent: 'Отсутствовал',
    late: 'Опоздал',
    excused: 'Уважительная причина',
    sick: 'Болел',
    not_marked: 'Не отмечен'
  }[value] ?? value
}

function attendanceColor(value: string): 'success' | 'warning' | 'error' | 'info' | 'neutral' {
  if (value === 'present') return 'success'
  if (value === 'late') return 'warning'
  if (value === 'absent') return 'error'
  if (value === 'excused') return 'info'
  if (value === 'sick') return 'neutral'
  if (value === 'not_marked') return 'neutral'
  return 'neutral'
}

interface LessonRow {
  key: string
  occurrenceStart: string
  attendance: string | null
  homework: StudentJournalHomework | null
  grade: number | null
}

/** Объединяет записи посещения, ДЗ и оценок по одному занятию периода. */
const lessonRows = computed<LessonRow[]>(() => {
  if (!report.value) return []
  const rows = new Map<string, LessonRow>()
  function rowFor(occurrenceStart: string): LessonRow {
    const key = occurrenceStart || 'unknown'
    const existing = rows.get(key)
    if (existing) return existing
    const created: LessonRow = { key, occurrenceStart, attendance: null, homework: null, grade: null }
    rows.set(key, created)
    return created
  }
  for (const item of report.value.attendance ?? []) {
    const row = rowFor(item.occurrence_start)
    row.attendance = item.attendance
    row.grade = item.grade
  }
  for (const item of report.value.lesson_work?.records ?? []) {
    const row = rowFor(item.occurrence_start)
    if (!row.attendance) row.attendance = item.attendance
    if (row.grade == null) row.grade = item.grade
  }
  for (const item of report.value.homework ?? []) {
    rowFor(item.occurrence_start).homework = item
  }
  return [...rows.values()].sort((a, b) => a.occurrenceStart.localeCompare(b.occurrenceStart))
})

const lessonGradeColumns = computed(() => report.value?.lesson_work?.grade_columns ?? report.value?.lesson_work?.columns ?? [])
const lessonGradeCells = computed(() => report.value?.lesson_work?.grade_cells ?? report.value?.lesson_work?.cells ?? [])
const lessonAssignmentResults = computed(() => report.value?.lesson_work?.assignment_results ?? [])

function lessonGradeCellValue(columnId: string) {
  return lessonGradeCells.value.find(c => c.column_id === columnId)?.value ?? null
}
function lessonGradeResult(columnId: string) {
  return lessonAssignmentResults.value.find(r => r.column_id === columnId)
}
function lessonGradeDisplay(column: { id: string, source_kind: string, effective_min_value: number, effective_max_value: number }) {
  if (column.source_kind === 'assignment') {
    const r = lessonGradeResult(column.id)
    if (!r || r.status === 'not_started') return { label: '\u2014', color: undefined as string | undefined }
    if (r.score == null) return { label: r.status === 'in_progress' ? 'в процессе' : '\u2014', color: undefined as string | undefined }
    const label = r.max_score != null ? `${r.score}/${r.max_score}` : String(r.score)
    const color = (r.max_score != null && r.max_score > 0) ? gradeColor(r.score, 0, r.max_score) : undefined
    return { label, color }
  }
  const value = lessonGradeCellValue(column.id)
  return { label: value == null ? '\u2014' : String(value), color: gradeColor(value, column.effective_min_value, column.effective_max_value) }
}

const combinedWorkVisible = computed(() => {
  const visibility = report.value?.visibility
  return Boolean(visibility && (
    visibility.attendance || visibility.homework || visibility.lesson_work
  ))
})

const currentGrade = computed(() => averageGrade(report.value?.lesson_work?.records))
const previousGrade = computed(() => averageGrade(report.value?.comparison?.lesson_work?.records))
const currentPrimary = computed(() => averageOf((report.value?.results ?? []).map(item => item.score)))
const previousPrimary = computed(() => averageOf((report.value?.comparison?.results ?? []).map(item => item.score)))

const dailyDynamics = computed(() => report.value?.daily_dynamics ?? [])
const dailyDynamicsMax = computed(() =>
  Math.max(
    1,
    ...dailyDynamics.value.map(point => Math.max(point.tasks_solved, point.tasks_correct))
  )
)

function dailyBarHeight(value: number, max: number): string {
  if (value <= 0) {
    return '0px'
  }
  const safeMax = Math.max(1, max)
  const px = Math.round((value / safeMax) * 90)
  return `${Math.max(4, px)}px`
}

onMounted(async () => {
  try {
    report.value = await api.get(String(route.params.token ?? ''))
  } catch (err) {
    rateLimited.value = httpStatus(err) === 429
    notFound.value = !rateLimited.value
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <main class="min-h-screen bg-default px-4 py-8">
    <UContainer class="max-w-3xl">
      <div
        v-if="loading"
        class="py-16 text-center"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-8 animate-spin text-muted"
        />
      </div>
      <UCard
        v-else-if="rateLimited"
        class="mx-auto max-w-lg text-center"
      >
        <UIcon
          name="i-lucide-clock-3"
          class="mx-auto mb-3 size-10 text-muted"
        />
        <h1 class="text-xl font-semibold">
          Слишком много запросов
        </h1>
        <p class="mt-2 text-sm text-muted">
          Слишком много запросов, подождите минуту.
        </p>
      </UCard>
      <UCard
        v-else-if="notFound"
        class="mx-auto max-w-lg text-center"
      >
        <UIcon
          name="i-lucide-link-2-off"
          class="mx-auto mb-3 size-10 text-muted"
        />
        <h1 class="text-xl font-semibold">
          Отчёт недоступен
        </h1>
        <p class="mt-2 text-sm text-muted">
          Ссылка неверна, истекла или была отозвана.
        </p>
      </UCard>
      <template v-else-if="report">
        <header class="mb-6">
          <h1 class="text-2xl font-semibold text-highlighted">
            Отчёт об успеваемости
          </h1>
          <p class="mt-1 text-sm text-muted">
            Период: {{ report.period.from }} — {{ report.period.to }} · сравнение с {{ report.comparison_period.from }} — {{ report.comparison_period.to }}
          </p>
        </header>
        <div class="space-y-4">
          <UCard v-if="report.visibility.results && report.results">
            <template #header>
              <h2 class="font-semibold">
                Результаты вариантов
              </h2>
            </template>
            <div class="mb-3 flex flex-wrap items-center gap-2 text-sm">
              <span class="text-muted">Средний первичный балл за вариант: {{ formatMetric(currentPrimary) }}</span>
              <UBadge
                :color="deltaColor(currentPrimary, previousPrimary)"
                variant="subtle"
                :label="`Δ ${deltaLabel(currentPrimary, previousPrimary)}`"
              />
              <span class="text-xs text-muted">ранее {{ formatMetric(previousPrimary) }}</span>
            </div>
            <div class="space-y-2 text-sm">
              <div
                v-for="result in report.results"
                :key="result.attempt_id"
                class="flex items-center justify-between gap-3"
              >
                <span>{{ result.variant.title || 'Вариант' }}</span>
                <UBadge
                  :label="presentJournalResult(result).label"
                  :color="presentJournalResult(result).color"
                  variant="subtle"
                  :title="presentJournalResult(result).title"
                />
              </div>
            </div>
          </UCard>
          <UCard v-if="report.visibility.dynamics && (report.daily_dynamics || report.dynamics)">
            <template #header>
              <h2 class="font-semibold">
                Динамика
              </h2>
            </template>
            <template v-if="dailyDynamics.length">
              <p class="mb-2 text-xs text-muted">
                Задания с сохранённым ответом и верные ответы по дням; учитываются все попытки,
                включая незавершённые.
              </p>
              <div class="mb-2 flex flex-wrap items-center gap-4 text-xs text-muted">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-2.5 rounded-sm bg-sky-500" /> Решено заданий
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-2.5 rounded-sm bg-emerald-500" /> Верно
                </span>
              </div>
              <div class="flex h-36 items-end gap-2 border-b border-l border-slate-200 px-2 pb-2">
                <div
                  v-for="(point, index) in dailyDynamics"
                  :key="`${point.date}-${index}`"
                  class="flex min-w-0 flex-1 flex-col items-center justify-end gap-1"
                  :title="`${formatReportDate(point.date)}: решено заданий — ${point.tasks_solved}, верно — ${point.tasks_correct}`"
                >
                  <div class="flex w-full items-end justify-center gap-1">
                    <div class="flex w-1/2 max-w-4 flex-col items-center gap-0.5">
                      <span class="text-[10px] font-medium text-highlighted">{{ point.tasks_solved }}</span>
                      <div
                        class="w-full rounded-t bg-sky-500"
                        :style="{ height: dailyBarHeight(point.tasks_solved, dailyDynamicsMax) }"
                      />
                    </div>
                    <div class="flex w-1/2 max-w-4 flex-col items-center gap-0.5">
                      <span class="text-[10px] font-medium text-emerald-700">{{ point.tasks_correct }}</span>
                      <div
                        class="w-full rounded-t bg-emerald-500"
                        :style="{ height: dailyBarHeight(point.tasks_correct, dailyDynamicsMax) }"
                      />
                    </div>
                  </div>
                  <span class="w-full truncate text-center text-[10px] text-muted">{{ formatReportDate(point.date) }}</span>
                </div>
              </div>
            </template>
            <template v-else-if="report.dynamics?.length">
              <p class="mb-2 text-xs text-muted">
                Первичные баллы по завершённым попыткам и черновикам тренажёра по датам (старый формат отчёта).
              </p>
              <div class="flex h-32 items-end gap-1 border-b border-l border-slate-200 px-2 pb-2">
                <div
                  v-for="(point, index) in report.dynamics"
                  :key="`${point.date}-${index}`"
                  class="flex min-w-0 flex-1 flex-col items-center gap-1"
                >
                  <span class="text-[11px] font-medium text-highlighted">{{ point.score ?? '—' }}</span>
                  <div
                    class="w-full max-w-8 rounded-t bg-sky-500"
                    :style="{ height: `${Math.max(8, ((Number(point.score ?? 0) / Math.max(1, ...report.dynamics.map(item => Number(item.score ?? 0))))) * 100)}%` }"
                    :title="`${formatReportDate(point.date)}: ${point.score ?? '—'} перв. балл.${point.is_finished === false || point.finished === false ? ' · черновик тренажёра (учтён в статистике)' : ''}`"
                  />
                  <span class="w-full truncate text-center text-[10px] text-muted">{{ formatReportDate(point.date) }}</span>
                </div>
              </div>
            </template>
            <p
              v-else
              class="text-sm text-muted"
            >
              Нет данных дневной динамики.
            </p>
          </UCard>
          <UCard v-if="report.visibility.task_numbers && report.task_numbers">
            <template #header>
              <h2 class="font-semibold">
                Номера заданий
              </h2>
            </template>
            <p class="mb-2 text-xs text-muted">
              Доля верных от проверенных заданий номера; задания на проверке учитываются отдельно.
            </p>
            <StudentJournalTaskNumbers :tasks="report.task_numbers" />
          </UCard>
          <UCard v-if="combinedWorkVisible">
            <template #header>
              <h2 class="font-semibold">
                Посещение, ДЗ и работа на занятиях
              </h2>
            </template>
            <div class="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
              <span v-if="report.visibility.attendance">
                Посещено: <b>{{ (report.attendance ?? []).filter(item => item.attendance === 'present' || item.attendance === 'late').length }}/{{ (report.attendance ?? []).length }}</b>
              </span>
              <span v-if="report.visibility.homework">
                ДЗ в срок: <b>{{ homeworkOnTimeCount(report.homework ?? []) }}/{{ (report.homework ?? []).length }}</b>
              </span>
              <span v-if="report.visibility.lesson_work">
                Средняя оценка: <b>{{ formatMetric(currentGrade) }}</b>
                <UBadge
                  :color="deltaColor(currentGrade, previousGrade)"
                  variant="subtle"
                  :label="`Δ ${deltaLabel(currentGrade, previousGrade)}`"
                />
              </span>
            </div>
            <p class="mb-3 text-xs text-muted">
              Шкала оценок: {{ report.lesson_work?.scale?.min ?? '—' }}–{{ report.lesson_work?.scale?.max ?? '—' }}.
              Срок ДЗ — дата занятия; черновик тренажёра учитывается как прогресс.
            </p>
            <div
              v-if="lessonRows.length"
              class="overflow-x-auto"
            >
              <table class="w-full min-w-[32rem] border-collapse text-left text-sm">
                <thead class="text-xs text-muted">
                  <tr>
                    <th class="border-b border-default py-1 pr-3">
                      Дата / занятие
                    </th>
                    <th
                      v-if="report.visibility.attendance || report.visibility.lesson_work"
                      class="border-b border-default py-1 pr-3"
                    >
                      Посещение
                    </th>
                    <th
                      v-if="report.visibility.homework"
                      class="border-b border-default py-1 pr-3"
                    >
                      ДЗ
                    </th>
                    <th
                      v-if="report.visibility.lesson_work"
                      class="border-b border-default py-1"
                    >
                      Оценка
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="row in lessonRows"
                    :key="row.key"
                    class="border-b border-muted/50"
                  >
                    <td class="py-2 pr-3 whitespace-nowrap">
                      {{ formatDateTime(row.occurrenceStart) }}
                    </td>
                    <td
                      v-if="report.visibility.attendance || report.visibility.lesson_work"
                      class="py-2 pr-3"
                    >
                      <UBadge
                        v-if="row.attendance"
                        :label="attendanceLabel(row.attendance)"
                        :color="attendanceColor(row.attendance)"
                        variant="subtle"
                        size="xs"
                      />
                      <span
                        v-else
                        class="text-muted"
                      >—</span>
                    </td>
                    <td
                      v-if="report.visibility.homework"
                      class="py-2 pr-3"
                    >
                      <UBadge
                        v-if="row.homework"
                        :label="presentHomeworkStatus(row.homework).label"
                        :color="presentHomeworkStatus(row.homework).color"
                        variant="subtle"
                        size="xs"
                        :title="presentHomeworkStatus(row.homework).title"
                      />
                      <span
                        v-else
                        class="text-muted"
                      >—</span>
                    </td>
                    <td
                      v-if="report.visibility.lesson_work"
                      class="py-2"
                    >
                      <span
                        v-if="row.grade != null"
                        class="inline-flex min-w-8 items-center justify-center rounded-md px-2 py-0.5 font-medium text-slate-900"
                        :style="{ backgroundColor: gradeColor(row.grade, report.lesson_work?.scale?.min ?? 1, report.lesson_work?.scale?.max ?? 5) ?? 'transparent' }"
                      >{{ row.grade }}</span>
                      <span
                        v-else
                        class="text-muted"
                      >—</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p
              v-else
              class="text-sm text-muted"
            >
              Нет данных по занятиям за период.
            </p>
          </UCard>

          <UCard v-if="(report.visibility.lesson_work || (report.visibility as any).lesson_grades) && ((report.visibility as any).lesson_grades ?? false) && lessonGradeColumns.length">
            <template #header>
              <h2 class="font-semibold">
                Оценки за занятия (доп. колонки)
              </h2>
            </template>
            <div class="overflow-x-auto">
              <table class="w-full min-w-[28rem] border-collapse text-left text-sm">
                <thead class="text-xs text-muted">
                  <tr>
                    <th class="border-b border-default py-1 pr-3">
                      Дата занятия
                    </th>
                    <th class="border-b border-default py-1 pr-3">
                      Колонка
                    </th>
                    <th class="border-b border-default py-1">
                      Оценка
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="col in lessonGradeColumns"
                    :key="col.id"
                    class="border-b border-muted/50"
                  >
                    <td class="py-2 pr-3 whitespace-nowrap text-muted">
                      {{ formatDateTime(col.occurrence_start) }}
                    </td>
                    <td class="py-2 pr-3">
                      <div class="font-medium text-highlighted">
                        {{ col.title }}
                      </div>
                      <div class="text-xs text-muted">
                        {{ col.source_kind === 'assignment' ? 'Назначение' : 'Ручная оценка' }}
                        <span v-if="col.effective_min_value != null"> · шкала {{ col.effective_min_value }}–{{ col.effective_max_value }}</span>
                      </div>
                    </td>
                    <td class="py-2">
                      <span
                        class="inline-flex min-w-10 items-center justify-center rounded-md border border-slate-200 px-2 py-1 text-xs font-medium"
                        :style="lessonGradeDisplay(col).color ? { color: lessonGradeDisplay(col).color, borderColor: lessonGradeDisplay(col).color } : undefined"
                      >{{ lessonGradeDisplay(col).label }}</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </UCard>
          <UCard v-if="report.visibility.parent_message && report.parent_message">
            <template #header>
              <h2 class="font-semibold">
                Сообщение учителя
              </h2>
            </template>
            <TaskHtml
              v-if="looksLikeHtml(report.parent_message)"
              :html="report.parent_message"
              class="rich-text-content text-sm"
            />
            <p
              v-else
              class="whitespace-pre-wrap text-sm"
            >
              {{ report.parent_message }}
            </p>
          </UCard>
        </div>
      </template>
    </UContainer>
  </main>
</template>
