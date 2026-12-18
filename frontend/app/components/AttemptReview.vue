<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { AnswerStatus, AttemptDetail, ReviewResult } from '~/types/api'
import { isImageFile, fileDownloadUrl } from '~/utils/files'
import { formatAnswerLines } from '~/utils/answers'
import { reviewAnswerFields } from '~/utils/review'

const props = withDefaults(defineProps<{
  detail: AttemptDetail
  showFullSimulation?: boolean
}>(), {
  showFullSimulation: false
})

const activeIndex = ref(0)
const activeHoverId = ref<string | null>(null)
const pinnedAnnotationId = ref<string | null>(null)

const palette = computed(() => props.detail.tasks.map((task, index) => ({
  index,
  label: task.order,
  status: task.status,
  answered: Boolean(
    task.user_answer?.trim()
    || Object.values(task.payload ?? {}).some(value => String(value ?? '').trim())
    || task.code?.trim()
    || task.comment?.trim()
    || task.attachments?.length
  )
})))

const activeTask = computed(() => props.detail.tasks[activeIndex.value] ?? null)

watch(activeHoverId, (id) => {
  if (!id) {
    return
  }
  document.querySelector(`[data-comment-id="${id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
})

const activeReview = computed<ReviewResult | null>(() => activeTask.value?.review ?? null)
const activeExamNumber = computed(() => activeTask.value?.exam_number ?? activeTask.value?.number ?? null)

const showFullSimulationBlock = computed(() => {
  return props.showFullSimulation && props.detail.registration_blank_number != null
})

function displayValue(value: string | null | undefined): string {
  return value?.trim() ? value : '—'
}
function toggleAnnotation(annotationId: string) {
  pinnedAnnotationId.value = pinnedAnnotationId.value === annotationId ? null : annotationId
  activeHoverId.value = pinnedAnnotationId.value
}

function onAnnotationKeydown(event: KeyboardEvent, annotationId: string) {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  toggleAnnotation(annotationId)
}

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
  return answerTableConfig(task.exam_number ?? task.number)
})

// Подполя ответа для подсветки фрагментов, отмеченных замечаниями.
const reviewFields = computed(() => reviewAnswerFields(
  activeTask.value?.part ?? 2,
  activeTask.value?.answer_spec ?? null,
  activeTask.value?.payload ?? null,
  activeTask.value?.user_answer
))

const reviewMax = computed(() =>
  (activeReview.value?.criterion_scores ?? []).reduce((sum, score) => sum + score.max_points, 0)
)

const showPointsBadge = computed(() => {
  const task = activeTask.value
  if (!task) {
    return false
  }
  // Автобалл Части 1 нужен для заданий 26/27 даже без ручной проверки.
  if (task.part === 1 && (activeExamNumber.value === 26 || activeExamNumber.value === 27)) {
    return true
  }
  // Для Части 2 без рубрики балл хранится непосредственно в ответе.
  return task.part === 2 && !(activeReview.value?.criterion_scores.length)
})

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
  if (status === 'incorrect') {
    return { label: 'Неверно', color: 'error', icon: 'i-lucide-x' }
  }
  return { label: 'Нет ответа', color: 'neutral', icon: 'i-lucide-circle' }
}

function moveTask(delta: number) {
  activeIndex.value = Math.min(Math.max(activeIndex.value + delta, 0), palette.value.length - 1)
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
        @keydown.right.prevent="moveTask(1)"
        @keydown.down.prevent="moveTask(1)"
        @keydown.left.prevent="moveTask(-1)"
        @keydown.up.prevent="moveTask(-1)"
        @click="activeIndex = item.index"
      />
    </div>

    <UCard
      v-if="showFullSimulationBlock"
      :ui="{ body: 'p-4 sm:p-4' }"
    >
      <div class="space-y-3">
        <p class="text-sm font-semibold text-highlighted">
          Полная имитация
        </p>
        <div class="grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <p class="text-xs uppercase tracking-wide text-muted">
              Номер бланка (введён учеником)
            </p>
            <p class="mt-1 font-mono text-highlighted">
              {{ displayValue(detail.registration_blank_number) }}
            </p>
          </div>
          <div>
            <p class="text-xs uppercase tracking-wide text-muted">
              Контрольная сумма
            </p>
            <p class="mt-1 font-mono text-highlighted">
              {{ displayValue(detail.checksum) }}
            </p>
          </div>
        </div>
      </div>
    </UCard>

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
            v-if="showPointsBadge"
            :label="`${activeTask.points ?? 0} из ${activeTask.max_points} баллов`"
            color="neutral"
            variant="subtle"
          />
        </div>
      </template>

      <div class="attempt-review-grid-container">
        <div
          class="attempt-review-grid"
          :class="activeReview ? 'attempt-review-grid--with-review' : ''"
        >
          <div class="min-w-0">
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
              <div
                v-if="activeTask.part === 1 && activeTask.key != null"
                class="mt-3 rounded-lg border border-success/30 bg-success/5 px-3 py-2 text-sm"
              >
                <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                  Правильный ответ
                </p>
                <AnswerTable
                  v-if="answerTable"
                  :model-value="activeTask.key"
                  :rows="answerTable.rows"
                  :cols="answerTable.cols"
                  readonly
                />
                <span
                  v-else
                  class="font-mono whitespace-pre-line text-success"
                >{{ formatAnswerLines(activeTask.key) }}</span>
              </div>
              <AnswerExtended
                v-if="!activeReview && activeTask.answer_type === 'extended'"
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
              v-if="activeTask.comment && !activeReview"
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
              v-if="activeTask.code && !activeReview"
              class="mt-4"
            >
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Код решения<span v-if="activeTask.code_language"> · {{ activeTask.code_language }}</span>
              </p>
              <CodeBlock
                :code="activeTask.code"
                :language="activeTask.code_language"
              />
            </div>

            <div
              v-if="activeTask.attachments?.length && !activeReview"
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
          </div>

          <!-- Результат ручной проверки Части 2 (ТЗ, раздел 10.4) -->
          <aside
            v-if="activeReview"
            class="attempt-review-sidebar min-w-0 space-y-3 rounded-xl border border-default p-3"
            aria-label="Проверка преподавателя"
          >
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-sm font-medium text-highlighted">Проверка преподавателя</span>
              <UBadge
                :label="reviewMax > 0 ? `${activeReview.total_score ?? 0} / ${reviewMax}` : 'Комментарий преподавателя'"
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
                <span class="min-w-0 break-words text-toned">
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
                  class="break-words rounded px-1 text-toned transition-colors"
                  :class="activeHoverId === annotation.id ? 'bg-yellow-400/20' : ''"
                  :data-comment-id="annotation.id"
                  tabindex="0"
                  role="button"
                  :aria-label="annotation.comment || annotation.quote || 'Замечание преподавателя'"
                  :aria-pressed="pinnedAnnotationId === annotation.id"
                  @mouseenter="activeHoverId = annotation.id"
                  @mouseleave="pinnedAnnotationId !== annotation.id && (activeHoverId = null)"
                  @click="pinnedAnnotationId = pinnedAnnotationId === annotation.id ? null : annotation.id; activeHoverId = pinnedAnnotationId"
                  @keydown="onAnnotationKeydown($event, annotation.id)"
                >
                  <span
                    v-if="annotation.points_delta"
                    class="text-warning"
                  >−{{ annotation.points_delta }} </span>
                  <span
                    v-if="annotation.quote"
                    class="break-words italic"
                  >«{{ annotation.quote }}» — </span>
                  <span
                    v-if="annotation.quote_stale"
                    class="text-warning"
                  >Цитата устарела, подсветка отключена — </span>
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
          </aside>
        </div>
      </div>
    </UCard>
  </div>
</template>

<style scoped>
  .attempt-review-grid-container {
    container-type: inline-size;
    min-width: 0;
  }

  .attempt-review-grid {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
    min-width: 0;
  }

  @container (min-width: 720px) {
    .attempt-review-grid--with-review {
      grid-template-columns: minmax(0, 1fr) minmax(280px, 340px);
      align-items: start;
    }
  }
</style>
