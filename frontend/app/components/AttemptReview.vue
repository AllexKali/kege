<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { AnswerStatus, AttemptDetail, ReviewResult } from '~/types/api'
import { isImageFile, fileDownloadUrl } from '~/utils/files'
import { formatAnswerLines } from '~/utils/answers'
import { answerFields } from '~/utils/review'

const props = defineProps<{ detail: AttemptDetail }>()

const activeIndex = ref(0)
const activeHoverId = ref<string | null>(null)

const palette = computed(() => props.detail.tasks.map((task, index) => ({
  index,
  label: task.order,
  status: task.status,
  answered: Boolean(task.user_answer && task.user_answer.trim() !== '')
})))

const activeTask = computed(() => props.detail.tasks[activeIndex.value] ?? null)

watch(activeHoverId, (id) => {
  if (!id) {
    return
  }
  document.querySelector(`[data-comment-id="${id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
})

const activeReview = computed<ReviewResult | null>(() => activeTask.value?.review ?? null)

/**
 * Табличная форма ответа для заданий 25, 26, 27 (легаси-информатика): и ответ
 * ученика, и ключ показываем таблицей — так же, как их вводит ученик.
 */
const answerTable = computed(() => {
  const task = activeTask.value
  if (!task) {
    return null
  }
  const type = task.answer_type ?? 'text'
  if (type !== 'text' && type !== 'table') {
    return null
  }
  return answerTableConfig(task.number)
})

// Подполя ответа для подсветки фрагментов, отмеченных замечаниями.
const reviewFields = computed(() => answerFields(
  activeTask.value?.answer_spec ?? null,
  activeTask.value?.payload ?? null
))

const reviewMax = computed(() =>
  (activeReview.value?.criterion_scores ?? []).reduce((sum, score) => sum + score.max_points, 0)
)

interface StatusMeta {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  icon: string
}

function statusMeta(status: AnswerStatus | null | undefined): StatusMeta {
  if (status === 'correct') {
    return { label: 'Верно', color: 'success', icon: 'i-lucide-check' }
  }
  if (status === 'partial') {
    return { label: 'Частично верно', color: 'warning', icon: 'i-lucide-minus' }
  }
  if (status === 'на_проверке') {
    return { label: 'На проверке', color: 'warning', icon: 'i-lucide-clock' }
  }
  return { label: 'Нет ответа', color: 'neutral', icon: 'i-lucide-circle' }
}

function paletteColor(status: AnswerStatus | null | undefined, answered: boolean): 'primary' | 'success' | 'warning' | 'error' | 'neutral' {
  if (status === 'correct') {
    return 'success'
  }
  if (status === 'partial') {
    return 'warning'
  }
  if (status === 'incorrect') {
    return 'error'
  }
  if (status === 'на_проверке') {
    return 'warning'
  }
  return answered ? 'primary' : 'neutral'
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap gap-2">
      <UButton
        v-for="item in palette"
        :key="item.index"
        :label="String(item.label)"
        :color="paletteColor(item.status, item.answered)"
        :variant="item.index === activeIndex ? 'solid' : 'subtle'"
        size="sm"
        :aria-label="`Задание ${item.label}`"
        @click="activeIndex = item.index"
      />
    </div>

    <UCard v-if="activeTask">
      <template #header>
        <div class="flex flex-wrap items-center gap-2">
          <UBadge
            :label="`Задание ${activeTask.order}`"
            color="primary"
            variant="subtle"
          />
          <UBadge
            :label="statusMeta(activeTask.status).label"
            :color="statusMeta(activeTask.status).color"
            :icon="statusMeta(activeTask.status).icon"
            variant="subtle"
          />
          <UBadge
            v-if="activeTask.max_points > 1"
            :label="`${activeTask.points ?? 0} из ${activeTask.max_points} баллов`"
            color="neutral"
            variant="subtle"
          />
        </div>
      </template>

      <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1">
        <TaskHtml :html="activeTask.text" />
      </div>

      <div
        v-if="activeTask.files.length"
        class="mt-4 flex flex-wrap gap-2"
      >
        <a
          v-for="file in activeTask.files"
          :key="file.id"
          :href="fileDownloadUrl(file.id)"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-toned hover:bg-elevated/60 transition-colors"
        >
          <UIcon
            :name="isImageFile(file.name) ? 'i-lucide-image' : 'i-lucide-file'"
            class="size-4 text-muted"
          />
          <span class="max-w-56 truncate">{{ file.name }}</span>
        </a>
      </div>

      <div
        v-if="activeReview || activeTask.answer_type === 'extended'"
        class="mt-4 rounded-xl border border-default p-3"
      >
        <ReviewAnswerView
          v-if="activeReview"
          :fields="reviewFields"
          :annotations="activeReview.annotations"
          :comment="activeTask.comment"
          :code="activeTask.code"
          :code-language="activeTask.code_language"
          :attachments="activeTask.attachments ?? []"
          :active-annotation-id="activeHoverId"
          disabled
          @hover="activeHoverId = $event"
        />
        <AnswerExtended
          v-else
          :spec="activeTask.answer_spec"
          :model-value="activeTask.payload ?? {}"
          readonly
        />
      </div>

      <div
        v-else
        class="mt-4 grid gap-2 text-sm sm:grid-cols-2"
      >
        <div class="text-muted">
          <p>Ваш ответ:</p>
          <AnswerTable
            v-if="answerTable"
            :model-value="activeTask.user_answer ?? ''"
            :rows="answerTable.rows"
            :cols="answerTable.cols"
            readonly
            class="mt-1"
          />
          <span
            v-else
            class="font-mono whitespace-pre-line text-highlighted"
          >{{ formatAnswerLines(activeTask.user_answer) || '—' }}</span>
        </div>
        <div
          v-if="activeTask.key != null"
          class="text-muted"
        >
          <p>Правильный:</p>
          <AnswerTable
            v-if="answerTable"
            :model-value="activeTask.key"
            :rows="answerTable.rows"
            :cols="answerTable.cols"
            readonly
            class="mt-1"
          />
          <span
            v-else
            class="font-mono whitespace-pre-line text-success"
          >{{ formatAnswerLines(activeTask.key) }}</span>
        </div>
      </div>

      <!-- Дополнительные каналы сдачи: комментарий ученика и код решения. -->
      <div
        v-if="activeTask.comment"
        class="mt-4 rounded-xl border border-default p-3"
      >
        <p class="mb-1 text-xs uppercase tracking-wide text-muted">
          Комментарий к ответу
        </p>
        <p class="whitespace-pre-line text-sm text-toned">
          {{ activeTask.comment }}
        </p>
      </div>

      <div
        v-if="activeTask.code"
        class="mt-4"
      >
        <p class="mb-1 text-xs uppercase tracking-wide text-muted">
          Код решения<span v-if="activeTask.code_language"> · {{ activeTask.code_language }}</span>
        </p>
        <pre class="overflow-auto rounded-lg border border-default bg-elevated p-3 text-xs text-toned"><code>{{ activeTask.code }}</code></pre>
      </div>

      <div
        v-if="activeTask.attachments?.length"
        class="mt-4 space-y-2"
      >
        <p class="text-xs uppercase tracking-wide text-muted">
          Файлы ответа
        </p>
        <a
          v-for="attachment in activeTask.attachments"
          :key="attachment.id"
          :href="attachment.url"
          target="_blank"
          rel="noopener noreferrer"
          class="flex min-w-0 items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-primary hover:underline"
        >
          <UIcon
            :name="attachment.content_type.startsWith('image/') ? 'i-lucide-image' : 'i-lucide-file'"
            class="size-4 shrink-0"
          />
          <span class="truncate">{{ attachment.filename }}</span>
          <span class="shrink-0 text-xs text-muted">{{ Math.max(1, Math.round(attachment.size / 1024)) }} КБ</span>
        </a>
      </div>

      <!-- Результат ручной проверки Части 2 (ТЗ, раздел 10.4) -->
      <div
        v-if="activeReview"
        class="mt-4 space-y-3 rounded-xl border border-default p-3"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="text-sm font-medium text-highlighted">Проверка преподавателя</span>
          <UBadge
            :label="`${activeReview.total_score ?? 0} / ${reviewMax}`"
            color="success"
            variant="subtle"
          />
        </div>

        <ul class="space-y-1 text-sm">
          <li
            v-for="score in activeReview.criterion_scores"
            :key="score.id"
            class="flex items-center justify-between gap-2"
          >
            <span class="text-toned">
              <span
                v-if="score.criterion_code"
                class="mr-1 font-mono text-xs text-muted"
              >{{ score.criterion_code }}</span>{{ score.criterion_title || 'Критерий' }}
            </span>
            <span class="font-mono text-highlighted">{{ score.points }} / {{ score.max_points }}</span>
          </li>
        </ul>

        <div v-if="activeReview.annotations.length">
          <p class="mb-1 text-xs uppercase tracking-wide text-muted">
            Замечания
          </p>
          <ul class="space-y-1 text-sm">
            <li
              v-for="annotation in activeReview.annotations"
              :key="annotation.id"
              class="rounded px-1 text-toned transition-colors"
              :class="activeHoverId === annotation.id ? 'bg-yellow-400/20' : ''"
              :data-comment-id="annotation.id"
              @mouseenter="activeHoverId = annotation.id"
              @mouseleave="activeHoverId = null"
            >
              <span
                v-if="annotation.points_delta"
                class="text-warning"
              >−{{ annotation.points_delta }} </span>
              <span
                v-if="annotation.quote"
                class="italic"
              >«{{ annotation.quote }}» — </span>
              {{ annotation.reason || 'замечание' }}
              <span
                v-if="annotation.comment"
                class="font-medium"
              >
                · Комментарий к фрагменту: {{ annotation.comment }}
              </span>
            </li>
          </ul>
        </div>

        <div v-if="activeReview.comment">
          <p class="mb-1 text-xs uppercase tracking-wide text-muted">
            Комментарий
          </p>
          <div class="text-sm text-toned">
            <TaskHtml :html="activeReview.comment" />
          </div>
        </div>
      </div>

      <div
        v-if="activeTask.reference_answer"
        class="mt-4 rounded-xl border border-default p-3"
      >
        <p class="mb-1 text-xs uppercase tracking-wide text-muted">
          Эталонный ответ
        </p>
        <div class="text-sm text-toned">
          <TaskHtml :html="activeTask.reference_answer" />
        </div>
      </div>

      <div
        v-if="activeTask.solve_text"
        class="mt-4 rounded-xl border border-primary/30 bg-primary/5 p-4"
      >
        <p class="mb-2 text-sm font-semibold text-highlighted">
          Авторское решение
        </p>
        <div class="text-sm text-toned">
          <TaskHtml :html="activeTask.solve_text" />
        </div>
      </div>
    </UCard>
  </div>
</template>
