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
    .filter(task =>
      task.review
      || Boolean(task.comment?.trim())
      || Boolean(task.code?.trim())
    )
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
              v-if="item.review?.comment"
              class="text-sm text-toned"
            >
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Комментарий учителя
              </p>
              <TaskHtml :html="item.review?.comment ?? ''" />
            </div>
            <div
              v-if="item.task.comment"
              class="text-sm text-toned"
            >
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Комментарий к ответу
              </p>
              <p class="whitespace-pre-line">
                {{ item.task.comment }}
              </p>
            </div>
            <div
              v-if="item.task.code"
              class="text-sm text-toned"
            >
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Код решения<span v-if="item.task.code_language"> · {{ item.task.code_language }}</span>
              </p>
              <pre class="overflow-auto rounded-lg border border-default bg-elevated p-3 text-xs"><code>{{ item.task.code }}</code></pre>
            </div>
            <ul
              v-if="item.review?.annotations.length"
              class="space-y-1 text-sm text-toned"
            >
              <li
                v-for="annotation in item.review?.annotations ?? []"
                :key="annotation.id"
              >
                <span
                  v-if="annotation.quote"
                  class="italic"
                >«{{ annotation.quote }}» — </span>
                <span v-if="annotation.points_delta">
                  Снято {{ annotation.points_delta }} балл(а): {{ annotation.reason }}
                </span>
                <span
                  v-if="annotation.comment"
                  class="font-medium"
                >
                  {{ annotation.points_delta ? ' · ' : 'Комментарий к фрагменту: ' }}{{ annotation.comment }}
                </span>
              </li>
            </ul>
            <ul
              v-if="item.review?.criterion_scores.length"
              class="space-y-1 text-sm text-toned"
            >
              <li
                v-for="score in item.review?.criterion_scores ?? []"
                :key="score.id"
                class="flex items-center justify-between gap-2"
              >
                <span>
                  <span
                    v-if="score.criterion_code"
                    class="mr-1 font-mono text-xs text-muted"
                  >{{ score.criterion_code }}</span>
                  {{ score.criterion_title || 'Критерий' }}
                </span>
                <span class="shrink-0 font-mono">{{ score.points }} / {{ score.max_points }}</span>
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
