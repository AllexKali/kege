<script setup lang="ts">
import type { AttemptDetail } from '~/types/api'

definePageMeta({ title: 'Разбор попытки', roles: ['student'] })

const route = useRoute()
const router = useRouter()
const attemptsApi = useAttemptsApi()

const detail = ref<AttemptDetail | null>(null)
const loading = ref(false)
const errorMessage = ref('')

const teacherFeedback = computed(() =>
  detail.value?.tasks
    .filter(task => task.review && (task.review.comment || task.review.annotations.length))
    .map(task => ({ task, review: task.review! })) ?? []
)

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    detail.value = await attemptsApi.detail(String(route.params.attemptId))
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить разбор')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div>
        <UButton
          label="Назад к результатам"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          class="mb-2"
          @click="router.push('/dashboard/results')"
        />
        <h1 class="text-xl font-semibold text-highlighted">
          Разбор попытки
        </h1>
        <p class="text-sm text-muted">
          Ответы, результаты и обратная связь учителя.
        </p>
      </div>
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

    <template v-else-if="detail">
      <div class="flex flex-wrap items-center gap-6">
        <div>
          <p class="text-2xl font-semibold text-highlighted">
            {{ detail.score ?? 0 }}<span class="text-lg text-muted">/{{ detail.max_score ?? detail.total_tasks }}</span>
          </p>
          <p class="text-xs text-muted">
            баллов
          </p>
        </div>
        <div>
          <p class="text-2xl font-semibold text-success">
            {{ detail.correct_answers }}
          </p>
          <p class="text-xs text-muted">
            верно
          </p>
        </div>
        <div>
          <p class="text-2xl font-semibold text-warning">
            {{ detail.partial_answers ?? 0 }}
          </p>
          <p class="text-xs text-muted">
            частично
          </p>
        </div>
        <div v-if="detail.test_score != null">
          <p class="text-2xl font-semibold text-primary">
            {{ detail.test_score }}
          </p>
          <p class="text-xs text-muted">
            тестовый балл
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

      <UAlert
        v-if="!detail.is_finished"
        color="warning"
        variant="subtle"
        icon="i-lucide-clock"
        title="Попытка ещё не завершена"
        description="Видны ваши ответы и задания. Правильные ответы, эталон и отзыв учителя появятся после сдачи."
      />

      <UAlert
        v-else-if="!detail.answers_revealed"
        color="neutral"
        variant="subtle"
        icon="i-lucide-eye-off"
        title="Правильные ответы скрыты"
        description="Видно, где задание решено верно, частично или неверно. Эталонные ответы и решения отключены в настройках назначения."
      />

      <AttemptReview :detail="detail" />
    </template>
  </div>
</template>
