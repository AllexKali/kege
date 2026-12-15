<script setup lang="ts">
import type { StudentPublicReport } from '~/types/api'
import { homeworkOnTimeCount, presentJournalResult } from '~/utils/attemptStats'
import { formatDateTime } from '~/utils/datetime'
import { gradeColor } from '~/utils/gradeColor'
import { httpStatus } from '~/utils/httpRetry'

definePageMeta({ layout: false, title: 'Отчёт об успеваемости', public: true })
useHead({ meta: [{ name: 'robots', content: 'noindex, nofollow' }] })

const route = useRoute()
const api = usePublicStudentReportApi()
const report = ref<StudentPublicReport | null>(null)
const loading = ref(true)
const notFound = ref(false)
const rateLimited = ref(false)

function averageScore(results?: StudentPublicReport['results']): string {
  const scores = (results ?? [])
    .map(item => item.score)
    .filter((score): score is number => score != null)
  return scores.length
    ? (scores.reduce((sum, score) => sum + score, 0) / scores.length).toFixed(1)
    : '—'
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
    excused: 'Уважительная причина'
  }[value] ?? value
}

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
            <p class="mb-3 text-sm text-muted">
              Средний первичный балл за вариант: {{ averageScore(report.results) }} · ранее: {{ averageScore(report.comparison?.results) }}
            </p>
            <div class="space-y-2 text-sm">
              <div
                v-for="result in report.results"
                :key="result.attempt_id"
                class="flex justify-between gap-3"
              >
                <span>{{ result.variant.title || 'Вариант' }}</span>
                <span :title="presentJournalResult(result).title">
                  {{ presentJournalResult(result).label }}
                </span>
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
          <UCard v-if="report.visibility.homework && report.homework">
            <template #header>
              <h2 class="font-semibold">
                Домашние задания и сроки
              </h2>
            </template>
            <p class="text-sm">
              Сдано в срок: {{ homeworkOnTimeCount(report.homework) }} / {{ report.homework.length }}
              (включая черновики тренажёра)
            </p>
            <p class="mt-1 text-xs text-muted">
              Срок — дата занятия в календаре; выполнено — по числу решённых заданий.
              Черновик тренажёра учитывается как прогресс/выполнение и помечается как незавершённый;
              незавершённая проверочная не засчитывается как сданное ДЗ.
            </p>
          </UCard>
          <UCard v-if="report.visibility.attendance && report.attendance">
            <template #header>
              <h2 class="font-semibold">
                Посещение
              </h2>
            </template>
            <div class="space-y-1 text-sm">
              <div
                v-for="item in report.attendance"
                :key="`${item.calendar_event_id}-${item.occurrence_start}`"
              >
                {{ formatDateTime(item.occurrence_start) }} · {{ attendanceLabel(item.attendance) }}
              </div>
            </div>
          </UCard>
          <UCard v-if="report.visibility.lesson_work && report.lesson_work">
            <template #header>
              <h2 class="font-semibold">
                Работа на занятиях
              </h2>
            </template>
            <p class="text-sm">
              Шкала: {{ report.lesson_work.scale.min }}–{{ report.lesson_work.scale.max }}
            </p>
            <p class="mt-1 text-sm">
              Оценок: {{ report.lesson_work.records.filter(item => item.grade != null).length }}
            </p>
            <div
              v-if="report.lesson_work.records.some(item => item.grade != null)"
              class="mt-3 space-y-1 text-sm"
            >
              <div
                v-for="item in report.lesson_work.records.filter(item => item.grade != null)"
                :key="`grade-${item.calendar_event_id}-${item.occurrence_start}`"
                class="flex items-center justify-between gap-3"
              >
                <span class="text-muted">{{ formatDateTime(item.occurrence_start) }}</span>
                <span
                  class="inline-flex min-w-8 items-center justify-center rounded-md px-2 py-0.5 font-medium text-slate-900"
                  :style="{ backgroundColor: gradeColor(item.grade, report.lesson_work.scale.min, report.lesson_work.scale.max) ?? 'transparent' }"
                >
                  {{ item.grade }}
                </span>
              </div>
            </div>
          </UCard>
          <UCard v-if="report.visibility.parent_message && report.parent_message">
            <template #header>
              <h2 class="font-semibold">
                Сообщение учителя
              </h2>
            </template>
            <p class="whitespace-pre-wrap text-sm">
              {{ report.parent_message }}
            </p>
          </UCard>
        </div>
      </template>
    </UContainer>
  </main>
</template>
