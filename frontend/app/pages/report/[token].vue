<script setup lang="ts">
import type { StudentPublicReport } from '~/types/api'
import { formatDateTime } from '~/utils/datetime'
import { httpStatus } from '~/utils/httpRetry'

definePageMeta({ layout: false, title: 'Отчёт об успеваемости', public: true })
useHead({ meta: [{ name: 'robots', content: 'noindex, nofollow' }] })

const route = useRoute()
const api = usePublicStudentReportApi()
const report = ref<StudentPublicReport | null>(null)
const loading = ref(true)
const notFound = ref(false)
const rateLimited = ref(false)

function formatDuration(seconds: number) {
  const minutes = Math.round(seconds / 60)
  return minutes < 60 ? `${minutes} мин` : `${Math.floor(minutes / 60)} ч ${minutes % 60} мин`
}

function averageScore(results?: StudentPublicReport['results']): string {
  const scores = (results ?? [])
    .map(item => item.score)
    .filter((score): score is number => score != null)
  return scores.length
    ? (scores.reduce((sum, score) => sum + score, 0) / scores.length).toFixed(1)
    : '—'
}

function attendanceLabel(value: string): string {
  return {
    present: 'Был',
    absent: 'Отсутствовал',
    late: 'Опоздал',
    excused: 'Уважительная причина'
  }[value] ?? value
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
              Средний балл: {{ averageScore(report.results) }} · ранее: {{ averageScore(report.comparison?.results) }}
            </p>
            <div class="space-y-2 text-sm">
              <div
                v-for="result in report.results"
                :key="result.attempt_id"
                class="flex justify-between gap-3"
              >
                <span>{{ result.variant.title || 'Вариант' }}</span><span>{{ result.finished ? (result.score ?? '—') : 'Не завершён' }}</span>
              </div>
            </div>
          </UCard>
          <UCard v-if="report.visibility.dynamics && report.dynamics">
            <template #header>
              <h2 class="font-semibold">
                Динамика
              </h2>
            </template>
            <div class="flex h-32 items-end gap-1">
              <div
                v-for="point in report.dynamics"
                :key="`${point.date}-${point.score}`"
                class="flex-1 rounded-t bg-primary/70"
                :style="{ height: `${Math.max(8, Math.min(100, Number(point.score ?? 0) * 4))}%` }"
                :title="`${point.date}: ${point.score ?? '—'}`"
              />
            </div>
          </UCard>
          <UCard v-if="report.visibility.task_numbers && report.task_numbers">
            <template #header>
              <h2 class="font-semibold">
                Номера заданий
              </h2>
            </template>
            <div class="grid grid-cols-2 gap-2 text-sm">
              <div
                v-for="task in report.task_numbers"
                :key="task.number"
                class="rounded bg-elevated p-2"
              >
                №{{ task.number }} — {{ Math.round(task.correct_share * 100) }}%
              </div>
            </div>
          </UCard>
          <UCard v-if="report.visibility.homework && report.homework">
            <template #header>
              <h2 class="font-semibold">
                Домашние задания и сроки
              </h2>
            </template>
            <p class="text-sm">
              Сдано в срок: {{ report.homework.filter(item => item.submitted && item.on_time).length }} / {{ report.homework.length }}
            </p>
          </UCard>
          <UCard v-if="report.visibility.durations && report.durations">
            <template #header>
              <h2 class="font-semibold">
                Длительность попыток
              </h2>
            </template>
            <div class="space-y-1 text-sm">
              <div
                v-for="item in report.durations"
                :key="item.attempt_id"
              >
                Завершённая попытка: {{ formatDuration(item.seconds) }}
              </div>
            </div>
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
