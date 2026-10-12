<script setup lang="ts">
import type {
  AssignmentAnalytics,
  AssignmentResponse,
  AnswerStatus,
  AnalyticsSubmission,
  AttemptDetail
} from '~/types/api'

definePageMeta({ title: 'Аналитика', roles: ['teacher', 'admin'] })

const assignmentsApi = useAssignmentsApi()
const analyticsApi = useAnalyticsApi()
const attemptsApi = useAttemptsApi()
const toast = useToast()

const assignments = ref<AssignmentResponse[]>([])
const assignmentId = ref<number | undefined>(undefined)
const analytics = ref<AssignmentAnalytics | null>(null)
const loading = ref(false)
const errorMessage = ref('')

const assignmentItems = computed(() => assignments.value.map(assignment => ({
  value: assignment.id,
  label: `#${assignment.id} · ${assignment.variant_title ?? `Вариант ${assignment.test_template_id}`} · ${targetLabel(assignment)}`
})))

function targetLabel(assignment: AssignmentResponse): string {
  if (assignment.group_id != null) {
    return assignment.group_name ?? 'Группа'
  }
  return assignment.student_username ?? 'Ученик'
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    assignments.value = await assignmentsApi.list()
    if (assignments.value.length && assignmentId.value == null) {
      assignmentId.value = assignments.value[0]!.id
    }
    if (assignmentId.value != null) {
      analytics.value = await analyticsApi.assignment(assignmentId.value)
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить аналитику')
  } finally {
    loading.value = false
  }
}

async function loadAnalytics() {
  if (assignmentId.value == null) {
    analytics.value = null
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    analytics.value = await analyticsApi.assignment(assignmentId.value)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить аналитику')
    analytics.value = null
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(assignmentId, loadAnalytics)

const finishedSubmissions = computed(
  () => analytics.value?.submissions.filter(item => item.is_finished) ?? []
)

const averageScore = computed(() => {
  const scored = finishedSubmissions.value
    .map(item => item.score)
    .filter((value): value is number => value != null)
  if (!scored.length) {
    return null
  }
  return Math.round((scored.reduce((sum, value) => sum + value, 0) / scored.length) * 10) / 10
})

const search = ref('')
const sortedSubmissions = computed(() => {
  let list = [...(analytics.value?.submissions ?? [])]
  const term = search.value.trim().toLowerCase()
  if (term) {
    list = list.filter(item => item.username.toLowerCase().includes(term))
  }
  list.sort((a, b) => a.username.localeCompare(b.username))
  return list
})

function statusColor(status: AnswerStatus | undefined): string {
  if (status === 'correct') {
    return 'bg-success'
  }
  if (status === 'partial') {
    return 'bg-warning'
  }
  if (status === 'incorrect') {
    return 'bg-error'
  }
  return 'bg-elevated border border-default'
}

function statusTitle(order: number, submission: AnalyticsSubmission): string {
  const status = submission.statuses[String(order)]
  const label = status === 'correct'
    ? 'Верно'
    : status === 'partial'
      ? 'Частично верно'
      : status === 'incorrect'
        ? 'Неверно'
        : 'Нет ответа'
  return `Задание ${order}: ${label}`
}

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewStudent = ref<string | null>(null)

async function openReview(submission: AnalyticsSubmission) {
  reviewStudent.value = submission.username
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(submission.attempt_id)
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
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Аналитика
        </h1>
        <p class="text-sm text-muted">
          Результаты по назначению: баллы и статусы по каждому заданию.
        </p>
      </div>

      <USelect
        v-model="assignmentId"
        :items="assignmentItems"
        placeholder="Выберите назначение"
        icon="i-lucide-filter"
        class="w-full sm:w-96"
        :disabled="!assignments.length"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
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

    <template v-else-if="!assignments.length">
      <div class="rounded-xl border border-dashed border-default p-10 text-center">
        <UIcon
          name="i-lucide-calendar-clock"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          Назначений пока нет
        </p>
        <p class="text-sm text-muted mt-1">
          Назначьте вариант, чтобы отслеживать результаты учеников.
        </p>
        <UButton
          class="mt-4"
          label="К назначениям"
          icon="i-lucide-calendar-plus"
          color="primary"
          to="/dashboard/assignments"
        />
      </div>
    </template>

    <template v-else-if="analytics">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ analytics.submissions.length }}
          </p>
          <p class="text-sm text-muted">
            Всего попыток
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ finishedSubmissions.length }}
          </p>
          <p class="text-sm text-muted">
            Сдано работ
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averageScore ?? '—' }}
          </p>
          <p class="text-sm text-muted">
            Средний балл
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ analytics.max_score }}
          </p>
          <p class="text-sm text-muted">
            Максимум баллов
          </p>
        </UCard>
      </div>

      <UCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                :label="analytics.mode === 'trainer' ? 'Тренажёр' : 'Проверочная'"
                :icon="analytics.mode === 'trainer' ? 'i-lucide-dumbbell' : 'i-lucide-clipboard-check'"
                :color="analytics.mode === 'trainer' ? 'primary' : 'neutral'"
                variant="subtle"
              />
              <span class="text-sm text-muted">
                {{ analytics.variant_title ?? `Вариант #${analytics.test_template_id}` }}
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-3">
              <UInput
                v-model="search"
                placeholder="Поиск по ученику"
                icon="i-lucide-search"
                size="sm"
                class="w-full sm:w-52"
              />
              <div class="flex flex-wrap items-center gap-3 text-xs text-muted">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-success" /> верно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-warning" /> частично
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-error" /> неверно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-elevated border border-default" /> нет ответа
                </span>
              </div>
            </div>
          </div>
        </template>

        <div
          v-if="!analytics.submissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-users"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Ученики ещё не приступали
          </p>
          <p class="text-sm text-muted mt-1">
            Как только появятся попытки, здесь будет видна динамика по заданиям.
          </p>
        </div>
        <div
          v-else-if="!sortedSubmissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-user-search"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Ничего не найдено
          </p>
          <p class="text-sm text-muted mt-1">
            Измените поисковый запрос.
          </p>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th class="sticky left-0 z-10 bg-default px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Ученик
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Балл
                </th>
                <th
                  v-for="task in analytics.tasks"
                  :key="task.order"
                  class="px-1 py-2 text-center text-xs font-medium text-muted"
                  :title="`Задание ${task.order} (№${task.number})`"
                >
                  {{ task.order }}
                </th>
                <th class="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="submission in sortedSubmissions"
                :key="submission.attempt_id"
              >
                <td class="sticky left-0 z-10 bg-default px-3 py-2 whitespace-nowrap">
                  <p class="font-medium text-highlighted">
                    {{ submission.username }}
                  </p>
                  <p class="text-xs text-muted">
                    {{ submission.is_finished ? 'Сдано' : 'В процессе' }}
                  </p>
                </td>
                <td class="px-3 py-2 whitespace-nowrap font-mono text-toned">
                  {{ submission.score ?? 0 }}/{{ analytics.max_score }}
                </td>
                <td
                  v-for="task in analytics.tasks"
                  :key="task.order"
                  class="px-1 py-2"
                >
                  <span
                    class="block h-5 w-5 rounded-xs"
                    :class="statusColor(submission.statuses[String(task.order)])"
                    :title="statusTitle(task.order, submission)"
                  />
                </td>
                <td class="px-3 py-2 text-right">
                  <UButton
                    label="Разбор"
                    icon="i-lucide-search"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    @click="openReview(submission)"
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
      :title="reviewStudent ? `Попытка: ${reviewStudent}` : 'Разбор попытки'"
      :ui="{ content: 'max-w-3xl' }"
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
      </template>
    </UModal>
  </div>
</template>
