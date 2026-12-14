<script setup lang="ts">
import { reactive, watch } from 'vue'

import type {
  ReviewAnnotation,
  ReviewAnnotationPayload,
  ReviewDetail,
  ReviewEvent,
  ReviewResult
} from '~/types/api'
import {
  availableReasons,
  criterionScoresPayload,
  initialCheckedElements,
  initialCriterionPoints,
  reviewAnswerFields,
  reviewQuote,
  sumScores
} from '~/utils/review'
import { formatAnswerLines } from '~/utils/answers'
import { fileDownloadUrl, isImageFile } from '~/utils/files'
import { apiErrorCode } from '~/composables/useApi'
import { httpStatus } from '~/utils/httpRetry'

/**
 * Экран проверки ответа (ТЗ, разделы 10.2–10.4).
 *
 * Слева — задание и ответ ученика (выделяемый текст), справа — рубрика с
 * баллами, причины снятия баллов и журнал замечаний. Для Части 2 баллы
 * выставляет учитель; для Части 1 действует автопроверка, поэтому доступны
 * только комментарии к фрагментам. Действия: сохранить черновик, завершить
 * проверку, открыть завершённую проверку заново.
 */
definePageMeta({ title: 'Проверка ответа', roles: ['teacher', 'admin'] })

const route = useRoute()
const toast = useToast()
const reviewsApi = useReviewsApi()

const answerId = computed(() => String(route.params.answerId))

const detail = ref<ReviewDetail | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const saving = ref(false)
const conflictMessage = ref('')

const points = ref<number[]>([])
const checked = ref<number[][]>([])
const comment = ref('')
const annotations = ref<ReviewAnnotation[]>([])
const history = ref<ReviewEvent[]>([])
const answerStatus = ref<'correct' | 'partial' | 'incorrect' | 'на_проверке'>('incorrect')
const answerPoints = ref(0)

const pending = ref<{
  field: string | null
  start: number | null
  end: number | null
  quote: string | null
  region?: { attachmentId: string, x: number, y: number, width: number, height: number } | null
} | null>(null)
const activeHoverId = ref<string | null>(null)
const pinnedAnnotationId = ref<string | null>(null)
const editingCommentId = ref<string | null>(null)
const editingCommentText = ref('')
const editingRegionId = ref<string | null>(null)
const pendingForm = reactive<{
  criterion_id: string
  points_delta: number
  reason: string
  comment: string
}>({
  criterion_id: '',
  points_delta: 1,
  reason: '',
  comment: ''
})

const criteria = computed(() => detail.value?.rubric.criteria ?? [])
const fields = computed(() => reviewAnswerFields(
  detail.value?.task.part ?? 2,
  detail.value?.task.answer_spec ?? null,
  detail.value?.answer.payload ?? null,
  detail.value?.answer.user_answer
))
const reasons = computed(() => availableReasons(detail.value?.rubric.typical_reasons))
const isDone = computed(() => detail.value?.review?.status === 'done')
const maxTotal = computed(() =>
  criteria.value.reduce((sum, criterion) => sum + (Number(criterion.max_points) || 0), 0)
)
const total = computed(() => sumScores(points.value.map(value => ({ points: value }))))
const hasMismatch = computed(() =>
  detail.value?.review?.criterion_scores.some(score => score.reconciled === false) ?? false
)

/** Часть 1 проверяется автопроверкой: учитель может только комментировать. */
const isPart1 = computed(() => detail.value?.task.part === 1)
const autoPoints = computed(() => Number(detail.value?.answer.points ?? 0))
const autoMaxPoints = computed(() =>
  Number(detail.value?.answer.max_points ?? detail.value?.task.max_score ?? 0)
)
const autoStatusMeta = computed(() => {
  switch (detail.value?.answer.status) {
    case 'correct':
      return { label: 'Правильно', color: 'success' as const }
    case 'partial':
      return { label: 'Частично', color: 'warning' as const }
    case 'на_проверке':
      return { label: 'На проверке', color: 'neutral' as const }
    default:
      return { label: 'Неправильно', color: 'error' as const }
  }
})

const criterionItems = computed(() =>
  criteria.value.map(criterion => ({
    label: criterion.code ? `${criterion.code}. ${criterion.title}` : criterion.title,
    value: criterion.id ?? ''
  })).filter(item => item.value)
)

const reasonItems = computed(() => reasons.value.map(reason => ({ label: reason, value: reason })))

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await reviewsApi.get(answerId.value)
    detail.value = data
    conflictMessage.value = ''
    points.value = initialCriterionPoints(data.rubric.criteria, data.review)
    checked.value = initialCheckedElements(data.rubric.criteria, data.review)
    comment.value = data.review?.comment ?? ''
    annotations.value = data.review?.annotations ?? []
    await loadHistory()
    answerStatus.value = data.answer.status ?? 'incorrect'
    answerPoints.value = data.answer.points ?? 0
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить работу')
  } finally {
    loading.value = false
  }
}

onMounted(load)

watch(activeHoverId, (id) => {
  if (!id) {
    return
  }
  const element = document.querySelector(`[data-comment-id="${id}"]`)
  element?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
})

function applyReview(review: ReviewResult) {
  if (detail.value) {
    detail.value.review = review
  }
  annotations.value = review.annotations
  points.value = initialCriterionPoints(criteria.value, review)
  checked.value = initialCheckedElements(criteria.value, review)
}

function annotationPayload(annotation: ReviewAnnotation): ReviewAnnotationPayload {
  const rawValue = annotation.field && detail.value?.answer.payload
    ? detail.value.answer.payload[annotation.field]
    : null
  // Backend validates quote against the stored value. Rich-text is displayed
  // as plain text in the selector, so its DOM offsets cannot produce a
  // reliable HTML quote; omit it while retaining the validated range.
  const quote = reviewQuote(rawValue, annotation.quote)
  return {
    id: annotation.id,
    criterion_id: annotation.criterion_id,
    criterion_title: annotation.criterion_title,
    element_index: annotation.element_index,
    element_label: annotation.element_label,
    points_delta: annotation.points_delta,
    reason: annotation.reason,
    comment: annotation.comment,
    field: annotation.field,
    start: annotation.start,
    end: annotation.end,
    quote,
    quote_stale: annotation.quote_stale ?? false,
    attachment_id: annotation.attachment_id,
    image_x: annotation.image_x,
    image_y: annotation.image_y,
    image_width: annotation.image_width,
    image_height: annotation.image_height,
    version: detail.value?.review?.version
  }
}

async function loadHistory() {
  try {
    history.value = (await reviewsApi.history(answerId.value)).items
  } catch {
    history.value = []
  }
}

function buildPayload() {
  // Часть 1 проверяется автоматически: учитель только комментирует, поэтому
  // статус и баллы не передаём — иначе можно перезаписать результат
  // автопроверки.
  if (isPart1.value) {
    return {
      comment: comment.value || null,
      criterion_scores: [],
      annotations: annotations.value.map(annotationPayload),
      answer_status: null,
      answer_points: null,
      version: detail.value?.review?.version
    }
  }
  return {
    comment: comment.value || null,
    criterion_scores: criterionScoresPayload(criteria.value, points.value, checked.value),
    annotations: annotations.value.map(annotationPayload),
    answer_status: criteria.value.length ? null : (answerStatus.value === 'на_проверке' ? null : answerStatus.value),
    answer_points: answerStatus.value === 'partial' ? Number(answerPoints.value) || 0 : null,
    version: detail.value?.review?.version
  }
}

function isConflict(err: unknown): boolean {
  return httpStatus(err) === 409
    || ['review_conflict', 'review_version_stale'].includes(apiErrorCode(err) ?? '')
}

function handleConflict() {
  conflictMessage.value = 'Проверка уже изменена другим преподавателем. Ваши данные не отправлены — загрузите актуальную версию и повторите правки.'
}

function eventLabel(event: { event_type: string }): string {
  const labels: Record<string, string> = {
    review_created: 'Проверка создана',
    review_saved: 'Черновик сохранён',
    review_completed: 'Проверка завершена',
    review_reopened: 'Проверка открыта заново',
    annotation_added: 'Замечание добавлено',
    annotation_updated: 'Замечание изменено',
    annotation_deleted: 'Замечание удалено',
    review_mismatch_confirmed: 'Расхождение подтверждено'
  }
  return labels[event.event_type] ?? event.event_type.replaceAll('_', ' ')
}

function onFragment(fragment: { field: string, start: number, end: number, quote: string }) {
  if (isDone.value) {
    return
  }
  pending.value = { field: fragment.field, start: fragment.start, end: fragment.end, quote: fragment.quote, region: null }
  pendingForm.criterion_id = criteria.value[0]?.id ?? ''
  pendingForm.reason = reasons.value[0] ?? ''
  pendingForm.points_delta = 1
  pendingForm.comment = ''
}

function onRegion(region: { attachmentId: string, x: number, y: number, width: number, height: number }) {
  if (isDone.value) {
    return
  }
  if (editingRegionId.value) {
    const target = annotations.value.find(item => item.id === editingRegionId.value)
    if (target) {
      void updateRegion(target, region)
    }
    editingRegionId.value = null
    return
  }
  pending.value = { field: null, start: null, end: null, quote: null, region }
  pendingForm.criterion_id = criteria.value[0]?.id ?? ''
  pendingForm.reason = reasons.value[0] ?? ''
  pendingForm.points_delta = 1
  pendingForm.comment = ''
}

async function updateRegion(annotation: ReviewAnnotation, region: { attachmentId: string, x: number, y: number, width: number, height: number }) {
  try {
    const updated = await reviewsApi.updateAnnotation(answerId.value, annotation.id, {
      ...annotationPayload(annotation),
      attachment_id: region.attachmentId,
      image_x: region.x,
      image_y: region.y,
      image_width: region.width,
      image_height: region.height
    })
    annotations.value = annotations.value.map(item => item.id === annotation.id ? updated : item)
    if (detail.value?.review) detail.value.review.version = (detail.value.review.version ?? 0) + 1
    await loadHistory()
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось изменить рамку'), color: 'error' })
  }
}

function cancelPending() {
  pending.value = null
}

function cancelRegionEdit() {
  editingRegionId.value = null
}

function toggleAnnotation(annotation: ReviewAnnotation) {
  pinnedAnnotationId.value = pinnedAnnotationId.value === annotation.id ? null : annotation.id
  activeHoverId.value = pinnedAnnotationId.value
}

function onAnnotationKeydown(event: KeyboardEvent, annotation: ReviewAnnotation) {
  if (event.key !== 'Enter' && event.key !== ' ') {
    return
  }
  event.preventDefault()
  toggleAnnotation(annotation)
}

async function addAnnotation(requested: 'comment' | 'deduction' | 'both') {
  const fragment = pending.value
  if (!fragment) {
    return
  }
  // В Части 1 допустим только комментарий без снятия баллов.
  const action: 'comment' | 'deduction' | 'both' = isPart1.value ? 'comment' : requested
  const pointsDelta = action === 'comment' ? 0 : Number(pendingForm.points_delta) || 0
  if ((action === 'deduction' || action === 'both')
    && (!pendingForm.criterion_id || pointsDelta <= 0 || !pendingForm.reason.trim())) {
    toast.add({
      title: 'Для снятия баллов укажите критерий, причину и количество баллов',
      color: 'warning'
    })
    return
  }
  if ((action === 'comment' || action === 'both') && !pendingForm.comment.trim()) {
    toast.add({ title: 'Введите текст замечания', color: 'warning' })
    return
  }
  const criterion = criteria.value.find(item => item.id === pendingForm.criterion_id)
  const payload: ReviewAnnotationPayload = {
    criterion_id: action === 'comment' ? null : pendingForm.criterion_id,
    criterion_title: criterion?.title ?? null,
    points_delta: pointsDelta,
    reason: action === 'comment' ? null : pendingForm.reason || null,
    comment: action === 'comment' || action === 'both' ? pendingForm.comment : null,
    field: fragment.field,
    start: fragment.start,
    end: fragment.end,
    quote: reviewQuote(
      fragment.field ? detail.value?.answer.payload?.[fragment.field] : null,
      fragment.quote
    ),
    attachment_id: fragment.region?.attachmentId ?? null,
    image_x: fragment.region?.x ?? null,
    image_y: fragment.region?.y ?? null,
    image_width: fragment.region?.width ?? null,
    image_height: fragment.region?.height ?? null,
    version: detail.value?.review?.version
  }
  try {
    const created = await reviewsApi.addAnnotation(answerId.value, payload)
    annotations.value = [...annotations.value, created]
    if (detail.value?.review) detail.value.review.version = (detail.value.review.version ?? 0) + 1
    await loadHistory()
    pending.value = null
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось сохранить действие'), color: 'error' })
  }
}

async function removeAnnotation(annotation: ReviewAnnotation) {
  try {
    await reviewsApi.deleteAnnotation(answerId.value, annotation.id, detail.value?.review?.version)
    annotations.value = annotations.value.filter(item => item.id !== annotation.id)
    if (detail.value?.review) detail.value.review.version = (detail.value.review.version ?? 0) + 1
    await loadHistory()
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось удалить замечание'), color: 'error' })
  }
}

function startEditComment(annotation: ReviewAnnotation) {
  editingCommentId.value = annotation.id
  editingCommentText.value = annotation.comment ?? ''
}

function cancelEditComment() {
  editingCommentId.value = null
  editingCommentText.value = ''
}

async function saveEditComment(annotation: ReviewAnnotation) {
  try {
    const updated = await reviewsApi.updateAnnotation(answerId.value, annotation.id, {
      ...annotationPayload(annotation),
      comment: editingCommentText.value || null,
      version: detail.value?.review?.version
    })
    annotations.value = annotations.value.map(item => item.id === annotation.id ? updated : item)
    if (detail.value?.review) detail.value.review.version = (detail.value.review.version ?? 0) + 1
    await loadHistory()
    editingCommentId.value = null
    editingCommentText.value = ''
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось сохранить комментарий'), color: 'error' })
  }
}

async function saveDraft() {
  saving.value = true
  try {
    const result = await reviewsApi.saveDraft(answerId.value, buildPayload())
    applyReview(result)
    toast.add({ title: 'Черновик сохранён', color: 'success' })
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось сохранить черновик'), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function complete() {
  saving.value = true
  try {
    const payload = buildPayload()
    let result: ReviewResult
    try {
      result = await reviewsApi.complete(answerId.value, payload)
    } catch (err) {
      // Не анализируем текст сообщения: код является частью контракта ошибки.
      if (apiErrorCode(err) !== 'review_mismatch') {
        if (isConflict(err)) handleConflict()
        throw err
      }
      if (!window.confirm('Сумма снятых баллов не совпадает с баллами критериев. Завершить с этим расхождением?')) {
        return
      }
      result = await reviewsApi.complete(answerId.value, {
        ...payload,
        allow_mismatch: true
      })
    }
    applyReview(result)
    toast.add({
      title: isPart1.value ? 'Комментарий сохранён' : 'Проверка завершена',
      color: 'success'
    })
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось завершить проверку'), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function reopen() {
  if (!window.confirm('Проверка будет скрыта от ученика, а балл ответа снят до повторного завершения. Открыть заново?')) {
    return
  }
  saving.value = true
  try {
    const result = await reviewsApi.reopen(answerId.value, detail.value?.review?.version)
    applyReview(result)
    toast.add({ title: 'Проверка открыта заново', color: 'info' })
  } catch (err) {
    if (isConflict(err)) handleConflict()
    toast.add({ title: apiErrorMessage(err, 'Не удалось открыть проверку заново'), color: 'error' })
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div class="flex items-center gap-3">
        <UButton
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          to="/dashboard/reviews"
        />
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            {{ isPart1 ? 'Комментарий к ответу Части 1' : 'Проверка Части 2' }}
          </h1>
          <p
            v-if="detail"
            class="text-sm text-muted"
          >
            {{ detail.student_username ?? detail.student_id }}
            · {{ detail.variant_title ?? `Вариант #${detail.test_template_id}` }}
            · задание №{{ detail.task.number }}
          </p>
        </div>
      </div>

      <div
        v-if="detail"
        class="flex w-full flex-wrap items-center gap-2 sm:w-auto sm:justify-end"
      >
        <UBadge
          v-if="isDone"
          :label="isPart1 ? 'Просмотрено' : 'Проверено'"
          color="success"
          icon="i-lucide-check"
          variant="subtle"
        />
        <UBadge
          v-if="detail.review?.version != null"
          :label="`Версия ${detail.review.version}`"
          color="neutral"
          variant="subtle"
        />
        <UBadge
          v-else-if="detail.review"
          label="Черновик"
          color="neutral"
          icon="i-lucide-pencil"
          variant="subtle"
        />
        <UButton
          v-if="isDone"
          label="Открыть заново"
          icon="i-lucide-rotate-ccw"
          color="neutral"
          variant="outline"
          :loading="saving"
          class="w-full sm:w-auto"
          @click="reopen"
        />
        <template v-else>
          <UButton
            label="Сохранить черновик"
            icon="i-lucide-save"
            color="neutral"
            variant="outline"
            :loading="saving"
            class="w-full sm:w-auto"
            @click="saveDraft"
          />
          <UButton
            :label="isPart1 ? 'Завершить просмотр' : 'Завершить проверку'"
            icon="i-lucide-check-check"
            color="primary"
            :loading="saving"
            class="w-full sm:w-auto"
            @click="complete"
          />
        </template>
      </div>
    </div>

    <UAlert
      v-if="isPart1"
      color="info"
      variant="subtle"
      icon="i-lucide-bot"
      title="Задание Части 1 проверяется автоматически"
      description="Балл и статус выставлены автопроверкой и не меняются. Вы можете оставить комментарий к ответу ученика."
    />

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
    />

    <UAlert
      v-if="conflictMessage"
      color="warning"
      variant="subtle"
      icon="i-lucide-git-compare-arrows"
      title="Обнаружен конфликт изменений"
      :description="conflictMessage"
      :actions="[{ label: 'Загрузить актуальную версию', icon: 'i-lucide-refresh-cw', color: 'warning', variant: 'outline', onClick: load }]"
    />

    <UAlert
      v-if="hasMismatch"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      title="Журнал замечаний и баллы расходятся"
      description="Проверьте снятые баллы по критериям. При завершении потребуется явное подтверждение."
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

    <div
      v-else-if="detail"
      class="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]"
    >
      <!-- Задание и ответ ученика -->
      <div class="space-y-4">
        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <span class="font-medium text-highlighted">Задание №{{ detail.task.number }}</span>
              <UBadge
                :label="`${detail.task.max_score} балл(ов)`"
                color="neutral"
                variant="subtle"
              />
            </div>
          </template>

          <div
            v-if="detail.task.stimulus && shouldShowStimulus(detail.task.stimulus, detail.task.text)"
            class="mb-4 rounded-lg border border-default bg-elevated/40 p-3"
          >
            <div class="mb-1 flex flex-wrap items-center gap-2">
              <UBadge
                v-if="detail.task.stimulus.numbers"
                :label="`№${detail.task.stimulus.numbers}`"
                color="primary"
                variant="subtle"
                size="sm"
              />
              <p
                v-if="detail.task.stimulus.title"
                class="text-sm font-medium text-highlighted"
              >
                {{ detail.task.stimulus.title }}
              </p>
            </div>
            <TaskHtml :html="detail.task.stimulus.content" />
          </div>

          <div class="text-sm leading-relaxed text-toned">
            <TaskHtml :html="detail.task.text" />
          </div>

          <div
            v-if="detail.task.files.length"
            class="mt-4 flex flex-wrap gap-2"
          >
            <a
              v-for="file in detail.task.files"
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
        </UCard>

        <UCard v-if="history.length">
          <template #header>
            <div class="flex items-center justify-between gap-2">
              <span class="font-medium text-highlighted">История проверки</span>
              <UBadge
                :label="String(history.length)"
                color="neutral"
                variant="subtle"
              />
            </div>
          </template>
          <ol class="space-y-3">
            <li
              v-for="event in history"
              :key="event.id"
              class="flex gap-2 text-sm"
            >
              <UIcon
                name="i-lucide-history"
                class="mt-0.5 size-4 shrink-0 text-muted"
              />
              <div class="min-w-0">
                <p class="text-highlighted">
                  {{ eventLabel(event) }}
                  <span
                    v-if="event.actor_id"
                    class="text-muted"
                  > · {{ event.actor_id }}</span>
                </p>
                <p class="text-xs text-muted">
                  {{ formatDateTime(event.created_at) }}
                </p>
              </div>
            </li>
          </ol>
        </UCard>

        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <span class="font-medium text-highlighted">Ответ ученика</span>
              <span class="text-xs text-muted">
                {{ isPart1
                  ? 'Выделите фрагмент, чтобы оставить комментарий'
                  : 'Выделите фрагмент, чтобы снять балл' }}
              </span>
            </div>
          </template>

          <ReviewAnswerView
            :fields="fields"
            :annotations="annotations"
            :disabled="isDone"
            :comment="detail.answer.comment"
            :code="detail.answer.code"
            :code-language="detail.answer.code_language"
            :attachments="detail.answer.attachments ?? []"
            :comment-only="isPart1"
            :active-annotation-id="activeHoverId"
            @fragment="onFragment"
            @region="onRegion"
            @hover="activeHoverId = $event"
          />
        </UCard>

        <UCard v-if="detail.task.key || detail.task.solve_text">
          <template #header>
            <span class="font-medium text-highlighted">Правильный ответ и авторское решение</span>
          </template>
          <div class="space-y-4 text-sm text-toned">
            <div v-if="detail.task.key">
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Правильный ответ
              </p>
              <div class="rounded-lg border border-success/30 bg-success/5 px-3 py-2">
                <span class="font-mono whitespace-pre-line text-success">{{ formatAnswerLines(detail.task.key) }}</span>
              </div>
            </div>
            <div v-if="detail.task.solve_text">
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Авторское решение
              </p>
              <TaskHtml :html="detail.task.solve_text" />
            </div>
          </div>
        </UCard>

        <UCard v-if="detail.rubric.reference_answer || detail.rubric.guidance">
          <template #header>
            <span class="font-medium text-highlighted">Эталон и указания</span>
          </template>
          <div class="space-y-3 text-sm text-toned">
            <div v-if="detail.rubric.reference_answer">
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Эталонный ответ
              </p>
              <TaskHtml :html="detail.rubric.reference_answer" />
            </div>
            <div v-if="detail.rubric.guidance">
              <p class="mb-1 text-xs uppercase tracking-wide text-muted">
                Указания по оцениванию
              </p>
              <div class="whitespace-pre-line">
                <TaskHtml :html="detail.rubric.guidance" />
              </div>
            </div>
          </div>
        </UCard>
      </div>

      <!-- Рубрика, замечания, комментарий -->
      <div class="space-y-4">
        <UCard v-if="!isPart1">
          <template #header>
            <span class="font-medium text-highlighted">Баллы по критериям</span>
          </template>
          <ReviewScorePanel
            v-model:points="points"
            :criteria="criteria"
            :checked="checked"
            :annotations="annotations"
            :criterion-scores="detail.review?.criterion_scores ?? []"
            :disabled="isDone"
            @update:checked="checked = $event"
          />
        </UCard>

        <UCard v-if="isPart1">
          <template #header>
            <span class="font-medium text-highlighted">Результат автопроверки</span>
          </template>
          <div class="space-y-3 text-sm">
            <div class="flex items-center justify-between">
              <span class="text-muted">Статус</span>
              <UBadge
                :label="autoStatusMeta.label"
                :color="autoStatusMeta.color"
                variant="subtle"
              />
            </div>
            <div class="flex items-center justify-between">
              <span class="text-muted">Баллы</span>
              <span class="font-semibold text-highlighted">{{ autoPoints }} / {{ autoMaxPoints }}</span>
            </div>
            <p class="text-xs text-muted">
              Балл выставляет автопроверка. Проверка учителя его не меняет — можно
              только оставить комментарий.
            </p>
          </div>
        </UCard>

        <UCard v-if="detail && !isPart1 && !criteria.length">
          <template #header>
            <span class="font-medium text-highlighted">Итог ответа</span>
          </template>
          <div class="space-y-3">
            <p class="text-xs text-muted">
              Рубрика не задана — выставьте итог вручную.
            </p>
            <USelect
              v-model="answerStatus"
              :items="[
                { label: 'Правильно', value: 'correct' },
                { label: 'Частично', value: 'partial' },
                { label: 'Неправильно', value: 'incorrect' }
              ]"
              :disabled="isDone"
            />
            <UInput
              v-if="answerStatus === 'partial'"
              v-model.number="answerPoints"
              type="number"
              min="0"
              :max="detail.answer.max_points ?? detail.task.max_score"
              step="0.5"
              label="Баллы"
              :disabled="isDone"
            />
          </div>
        </UCard>

        <UCard v-if="!isDone">
          <template #header>
            <span class="font-medium text-highlighted">Действие с выделением</span>
          </template>

          <div
            v-if="!pending"
            class="text-sm text-muted"
          >
            {{ isPart1
              ? 'Выделите фрагмент ответа слева, чтобы оставить комментарий.'
              : 'Выделите фрагмент ответа слева — выберите действие с выделением.' }}
          </div>

          <div
            v-else
            class="space-y-3"
          >
            <p
              v-if="pending.quote"
              class="rounded-md bg-warning/15 px-2 py-1 text-sm italic text-toned"
            >
              «{{ pending.quote }}»
            </p>
            <p
              v-else-if="pending.region"
              class="rounded-md bg-warning/15 px-2 py-1 text-sm italic text-toned"
            >
              Область на изображении
            </p>
            <template v-if="!isPart1">
              <UFormField label="Критерий">
                <USelect
                  v-model="pendingForm.criterion_id"
                  :items="criterionItems"
                  class="w-full"
                />
              </UFormField>
              <UFormField label="Типовая причина">
                <USelect
                  v-model="pendingForm.reason"
                  :items="reasonItems"
                  class="w-full"
                />
              </UFormField>
              <UFormField label="Снять баллов">
                <UInputNumber
                  v-model="pendingForm.points_delta"
                  :min="0"
                  :max="maxTotal"
                  :step="0.5"
                  class="w-32"
                />
              </UFormField>
            </template>
            <UFormField label="Комментарий к выделению">
              <UTextarea
                v-model="pendingForm.comment"
                :rows="3"
                placeholder="Что именно нужно исправить или учесть?"
              />
            </UFormField>
            <div class="grid gap-2 sm:grid-cols-2">
              <UButton
                label="Отмена"
                color="neutral"
                variant="ghost"
                class="w-full"
                @click="cancelPending"
              />
              <UButton
                :label="isPart1 ? 'Сохранить' : 'Только комментарий'"
                color="primary"
                class="w-full"
                @click="addAnnotation('comment')"
              />
              <template v-if="!isPart1">
                <UButton
                  label="Снять баллы"
                  color="warning"
                  class="w-full"
                  @click="addAnnotation('deduction')"
                />
                <UButton
                  label="Снять и прокомментировать"
                  color="primary"
                  class="w-full sm:col-span-2"
                  @click="addAnnotation('both')"
                />
              </template>
            </div>
          </div>
        </UCard>

        <UCard>
          <template #header>
            <div class="flex items-center justify-between">
              <span class="font-medium text-highlighted">
                {{ isPart1 ? 'Комментарии' : 'Комментарии и снятие баллов' }}
              </span>
              <UBadge
                :label="String(annotations.length)"
                color="neutral"
                variant="subtle"
              />
            </div>
          </template>

          <div
            v-if="!annotations.length"
            class="text-sm text-muted"
          >
            {{ isPart1 ? 'Комментариев пока нет.' : 'Комментариев и снятий баллов пока нет.' }}
          </div>

          <ul
            v-else
            class="space-y-2"
          >
            <li
              v-for="annotation in annotations"
              :key="annotation.id"
              class="rounded-lg border border-default p-2 text-sm transition-colors"
              :class="activeHoverId === annotation.id ? 'border-yellow-400 bg-yellow-400/10' : ''"
              :data-comment-id="annotation.id"
              tabindex="0"
              role="button"
              :aria-pressed="pinnedAnnotationId === annotation.id"
              :aria-label="annotation.comment || annotation.quote || 'Замечание преподавателя'"
              @mouseenter="activeHoverId = annotation.id"
              @mouseleave="pinnedAnnotationId !== annotation.id && (activeHoverId = null)"
              @click="toggleAnnotation(annotation)"
              @keydown="onAnnotationKeydown($event, annotation)"
            >
              <div class="flex items-start justify-between gap-2">
                <div class="min-w-0">
                  <p class="font-medium text-highlighted">
                    <span v-if="annotation.points_delta">
                      −{{ annotation.points_delta }} · {{ annotation.reason }}
                    </span>
                    <span v-if="annotation.comment">
                      {{ annotation.points_delta ? ' · ' : '' }}{{ annotation.comment }}
                    </span>
                    <span v-if="!annotation.points_delta && !annotation.comment">Комментарий</span>
                  </p>
                  <p
                    v-if="annotation.quote"
                    class="italic text-muted"
                  >
                    «{{ annotation.quote }}»
                  </p>
                  <p
                    v-if="annotation.quote_stale"
                    class="text-xs text-warning"
                  >
                    Цитата устарела: текст ответа изменён, подсветка отключена.
                  </p>
                  <p
                    v-if="annotation.attachment_id"
                    class="text-xs text-muted"
                  >
                    Область на изображении
                  </p>
                </div>
                <div class="flex shrink-0 items-center gap-1">
                  <UButton
                    v-if="!isDone && annotation.attachment_id"
                    icon="i-lucide-square-dashed"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    aria-label="Изменить рамку"
                    @click="editingRegionId = annotation.id"
                  />
                  <UButton
                    v-if="!isDone"
                    icon="i-lucide-pencil"
                    color="neutral"
                    variant="ghost"
                    size="xs"
                    aria-label="Редактировать комментарий"
                    @click="startEditComment(annotation)"
                  />
                  <UButton
                    v-if="!isDone"
                    icon="i-lucide-trash-2"
                    color="error"
                    variant="ghost"
                    size="xs"
                    aria-label="Удалить замечание"
                    @click="removeAnnotation(annotation)"
                  />
                </div>
              </div>
              <div
                v-if="editingCommentId === annotation.id"
                class="mt-2 space-y-2"
              >
                <UTextarea
                  v-model="editingCommentText"
                  :rows="3"
                  placeholder="Комментарий"
                />
                <div class="flex gap-2">
                  <UButton
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    label="Отмена"
                    @click="cancelEditComment"
                  />
                  <UButton
                    size="xs"
                    color="primary"
                    label="Сохранить"
                    @click="saveEditComment(annotation)"
                  />
                </div>
              </div>
              <UFormField
                v-else-if="!isDone && !isPart1"
                label="Причина"
                class="mt-2"
              >
                <UInput
                  :model-value="annotation.reason ?? ''"
                  size="sm"
                  class="w-full"
                  @update:model-value="annotation.reason = String($event)"
                />
              </UFormField>
              <p
                v-else-if="annotation.reason"
                class="mt-1 text-muted"
              >
                {{ annotation.reason }}
              </p>
              <div
                v-if="editingRegionId === annotation.id"
                class="mt-1 flex items-center justify-between gap-2 text-xs text-primary"
              >
                <span>Нарисуйте новую рамку на изображении.</span>
                <UButton
                  size="xs"
                  color="neutral"
                  variant="ghost"
                  label="Отмена"
                  aria-label="Отменить редактирование рамки"
                  @click="cancelRegionEdit"
                />
              </div>
            </li>
          </ul>
        </UCard>

        <UCard>
          <template #header>
            <span class="font-medium text-highlighted">Комментарий к работе</span>
          </template>
          <UEditor
            v-if="!isDone"
            v-model="comment"
            content-type="html"
            placeholder="Общий комментарий ученику"
            class="w-full"
          />
          <div
            v-else-if="comment"
            class="text-sm text-toned"
          >
            <TaskHtml :html="comment" />
          </div>
        </UCard>

        <div
          v-if="!isDone && !isPart1"
          class="flex items-center justify-between rounded-lg bg-elevated/60 px-4 py-3"
        >
          <span class="text-sm text-muted">Итог</span>
          <span class="text-lg font-semibold text-highlighted">{{ total }} / {{ maxTotal }}</span>
        </div>
      </div>
    </div>
  </div>
</template>
