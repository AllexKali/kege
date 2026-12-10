<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type { AttemptDetail, AttemptSummary } from '~/types/api'
import { sortableHeader } from '~/utils/table'

definePageMeta({ title: 'Мои результаты', roles: ['student'] })

const attemptsApi = useAttemptsApi()
const toast = useToast()

const attempts = ref<AttemptSummary[]>([])
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')

const columns: TableColumn<AttemptSummary>[] = [
  { id: 'variant', header: sortableHeader('Вариант'), enableSorting: true, accessorFn: row => variantLabel(row) },
  { id: 'mode', header: sortableHeader('Режим'), enableSorting: true, accessorFn: row => modeLabel(row.mode) },
  { id: 'status', header: sortableHeader('Статус'), enableSorting: true, accessorFn: row => (row.is_finished ? 1 : 0) },
  { id: 'score', accessorKey: 'score', header: sortableHeader('Балл'), enableSorting: true },
  { id: 'test', header: sortableHeader('Тестовый'), enableSorting: true, accessorFn: row => row.test_score ?? -1 },
  { id: 'started', accessorKey: 'started_at', header: sortableHeader('Начата'), enableSorting: true },
  { id: 'finished', accessorKey: 'finished_at', header: sortableHeader('Завершена'), enableSorting: true },
  { id: 'actions', header: '' }
]

// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'started', desc: true }])

const finished = computed(() => attempts.value.filter(item => item.is_finished))
const bestScore = computed(() => {
  const scores = attempts.value
    .filter(item => item.is_finished && item.score != null)
    .map(item => item.score as number)
  return scores.length ? Math.max(...scores) : null
})

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return attempts.value
  }
  return attempts.value.filter((item) => {
    return variantLabel(item).toLowerCase().includes(term)
      || modeLabel(item.mode).toLowerCase().includes(term)
      || String(item.test_template_id).includes(term)
  })
})

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    attempts.value = await attemptsApi.list()
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить результаты')
  } finally {
    loading.value = false
  }
}

onMounted(load)

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewTarget = ref<AttemptSummary | null>(null)
const teacherFeedback = computed(() =>
  review.value?.tasks
    .filter(task => task.review && (task.review.comment || task.review.annotations.length))
    .map(task => ({ task, review: task.review! })) ?? []
)

async function openReview(attempt: AttemptSummary) {
  reviewTarget.value = attempt
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(attempt.attempt_id)
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить разбор',
      description: apiErrorMessage(err),
      color: 'error'
    })
    reviewOpen.value = false
  } finally {
    reviewLoading.value = false
  }
}

function variantLabel(attempt: AttemptSummary): string {
  return attempt.variant_title ?? `Вариант #${attempt.test_template_id}`
}

/** Отображаемое название режима прохождения. */
function modeLabel(mode: string | null | undefined): string {
  if (!mode) {
    return ''
  }
  return mode === 'trainer' ? 'Тренажёр' : 'Проверочная'
}

function scoreLabel(attempt: AttemptSummary): string {
  // Незавершённая попытка ещё не имеет балла — не показываем выдуманный 0.
  if (attempt.score == null) {
    return '—'
  }
  const score = attempt.score
  if (attempt.max_score != null) {
    return `${score} / ${attempt.max_score}`
  }
  return String(score)
}

/** Тестовый балл (шкала перевода) — прочерк, если шкала не настроена. */
function testScoreLabel(attempt: AttemptSummary): string {
  return attempt.test_score == null ? '—' : String(attempt.test_score)
}

/** Дописать/переписать ответы Части 2 после сдачи (ТЗ, раздел 11). */
const resubmitOpen = ref(false)
const resubmitTarget = ref<AttemptSummary | null>(null)

function openResubmit(attempt: AttemptSummary) {
  resubmitTarget.value = attempt
  resubmitOpen.value = true
}

async function onResubmitted() {
  await load()
  // Обновляем разбор, если он открыт поверх таблицы.
  if (reviewOpen.value && reviewTarget.value) {
    try {
      review.value = await attemptsApi.detail(reviewTarget.value.attempt_id)
    } catch {
      // разбор не критичен
    }
  }
}

/** Можно ли ученику дописать Часть 2 по этой попытке. */
function canResubmit(attempt: AttemptSummary): boolean {
  return Boolean(attempt.is_finished && attempt.allow_resubmit_part2 && attempt.assignment_id != null)
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Мои результаты
        </h1>
        <p class="text-sm text-muted">
          История попыток, баллы и разбор ответов.
        </p>
      </div>
      <UInput
        v-model="search"
        placeholder="Поиск по варианту или режиму"
        icon="i-lucide-search"
        class="w-full sm:w-64"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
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

    <template v-else-if="!errorMessage">
      <div class="grid gap-4 sm:grid-cols-3">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ attempts.length }}
          </p>
          <p class="text-sm text-muted">
            Всего попыток
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ finished.length }}
          </p>
          <p class="text-sm text-muted">
            Сдано работ
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ bestScore ?? '—' }}
          </p>
          <p class="text-sm text-muted">
            Лучший балл
          </p>
        </UCard>
      </div>

      <div
        v-if="!attempts.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-trophy"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          Результатов пока нет
        </p>
        <p class="text-sm text-muted mt-1">
          Пройдите назначенное задание — результат появится здесь.
        </p>
        <UButton
          class="mt-4"
          label="К моим заданиям"
          icon="i-lucide-clipboard-list"
          color="primary"
          to="/dashboard/assignments"
        />
      </div>

      <UCard
        v-else-if="!filtered.length"
        :ui="{ body: 'p-0 sm:p-0' }"
      >
        <div class="p-10 text-center">
          <UIcon
            name="i-lucide-search"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Ничего не найдено
          </p>
          <p class="text-sm text-muted mt-1">
            Измените поисковый запрос.
          </p>
        </div>
      </UCard>

      <UCard
        v-else
        :ui="{ body: 'p-0 sm:p-0' }"
      >
        <UTable
          v-model:sorting="sorting"
          :data="filtered"
          :columns="columns"
        >
          <template #variant-cell="{ row }">
            <div class="min-w-0">
              <p class="font-medium text-highlighted truncate">
                {{ variantLabel(row.original) }}
              </p>
              <p class="text-xs text-muted font-mono">
                #{{ row.original.test_template_id }}
              </p>
            </div>
          </template>

          <template #mode-cell="{ row }">
            <UBadge
              v-if="row.original.mode"
              :label="modeLabel(row.original.mode)"
              :icon="row.original.mode === 'trainer' ? 'i-lucide-dumbbell' : 'i-lucide-clipboard-check'"
              :color="row.original.mode === 'trainer' ? 'primary' : 'neutral'"
              variant="subtle"
            />
            <span
              v-else
              class="text-muted"
            >—</span>
          </template>

          <template #status-cell="{ row }">
            <div class="flex flex-wrap items-center gap-1">
              <UBadge
                :label="row.original.is_finished ? 'Сдано' : 'В процессе'"
                :color="row.original.is_finished ? 'success' : 'warning'"
                variant="subtle"
              />
              <UBadge
                v-if="row.original.review_status === 'awaiting_review'"
                label="На проверке"
                color="warning"
                icon="i-lucide-clock"
                variant="subtle"
              />
              <UBadge
                v-else-if="row.original.review_status === 'reviewed'"
                label="Проверено"
                color="success"
                icon="i-lucide-clipboard-check"
                variant="subtle"
              />
            </div>
          </template>

          <template #score-cell="{ row }">
            <span class="font-mono text-toned">{{ scoreLabel(row.original) }}</span>
          </template>

          <template #test-cell="{ row }">
            <span
              class="font-mono"
              :class="row.original.test_score == null ? 'text-muted' : 'text-toned'"
            >
              {{ testScoreLabel(row.original) }}
            </span>
          </template>

          <template #started-cell="{ row }">
            <span class="text-sm text-toned">{{ formatDateTime(row.original.started_at) }}</span>
          </template>

          <template #finished-cell="{ row }">
            <span class="text-sm text-toned">{{ formatDateTime(row.original.finished_at) }}</span>
          </template>

          <template #actions-cell="{ row }">
            <div class="flex justify-end gap-1">
              <UButton
                label="Разбор"
                icon="i-lucide-search"
                color="neutral"
                variant="ghost"
                size="sm"
                @click="openReview(row.original)"
              />
              <UButton
                v-if="canResubmit(row.original)"
                label="Изменить Часть 2"
                icon="i-lucide-pencil-line"
                color="primary"
                variant="ghost"
                size="sm"
                @click="openResubmit(row.original)"
              />
              <UButton
                v-if="!row.original.is_finished && row.original.assignment_id != null"
                label="Продолжить"
                icon="i-lucide-play"
                color="primary"
                variant="ghost"
                size="sm"
                :to="`/dashboard/assignments/${row.original.assignment_id}`"
              />
            </div>
          </template>
        </UTable>
      </UCard>
    </template>

    <UModal
      v-model:open="reviewOpen"
      :title="reviewTarget ? `Разбор: ${variantLabel(reviewTarget)}` : 'Разбор попытки'"
      :description="reviewTarget && reviewTarget.mode === 'trainer'
        ? 'Режим тренажёра: ответы сохраняются по одному заданию.'
        : 'Проверочная работа: итоговая проверка после сдачи.'"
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

        <div
          v-else-if="review"
          class="space-y-4"
        >
          <div class="flex flex-wrap items-center gap-6">
            <div>
              <p class="text-2xl font-semibold text-highlighted">
                {{ review.score ?? 0 }}<span class="text-muted text-lg">/{{ review.max_score ?? review.total_tasks }}</span>
              </p>
              <p class="text-xs text-muted">
                баллов
              </p>
            </div>
            <div>
              <p class="text-2xl font-semibold text-success">
                {{ review.correct_answers }}
              </p>
              <p class="text-xs text-muted">
                верно
              </p>
            </div>
            <div>
              <p class="text-2xl font-semibold text-warning">
                {{ review.partial_answers ?? 0 }}
              </p>
              <p class="text-xs text-muted">
                частично
              </p>
            </div>
            <div v-if="review.test_score != null">
              <p class="text-2xl font-semibold text-primary">
                {{ review.test_score }}
              </p>
              <p class="text-xs text-muted">
                тестовый
              </p>
            </div>
          </div>

          <UCard
            v-if="teacherFeedback.length"
            class="border-primary/30 bg-primary/5"
          >
            <template #header>
              <div class="flex items-center gap-2">
                <UIcon
                  name="i-lucide-message-square-text"
                  class="size-5 text-primary"
                />
                <span class="font-medium text-highlighted">Обратная связь учителя</span>
              </div>
            </template>
            <div class="space-y-4">
              <div
                v-for="item in teacherFeedback"
                :key="item.task.task_id"
                class="space-y-2 border-b border-default pb-3 last:border-0 last:pb-0"
              >
                <p class="text-sm font-medium text-highlighted">
                  Задание №{{ item.task.number }}
                </p>
                <div
                  v-if="item.review.comment"
                  class="text-sm text-toned"
                >
                  <TaskHtml :html="item.review.comment" />
                </div>
                <ul
                  v-if="item.review.annotations.length"
                  class="space-y-1 text-sm text-toned"
                >
                  <li
                    v-for="annotation in item.review.annotations"
                    :key="annotation.id"
                  >
                    <span
                      v-if="annotation.quote"
                      class="italic"
                    >«{{ annotation.quote }}» — </span>
                    <span v-if="annotation.points_delta">
                      Снято {{ annotation.points_delta }} балл(а): {{ annotation.reason }}
                    </span>
                    <span v-if="annotation.comment">
                      {{ annotation.points_delta ? ' · ' : '' }}{{ annotation.comment }}
                    </span>
                  </li>
                </ul>
              </div>
            </div>
          </UCard>

          <p
            v-if="!review.answers_revealed"
            class="text-sm text-muted"
          >
            Правильные ответы скрыл преподаватель. Видно, где задание решено верно, частично или неверно.
          </p>

          <AttemptReview :detail="review" />
        </div>
      </template>
    </UModal>

    <ResubmitPart2Modal
      v-model:open="resubmitOpen"
      :attempt="resubmitTarget"
      @saved="onResubmitted"
    />
  </div>
</template>
