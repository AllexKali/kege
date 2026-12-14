<script setup lang="ts">
/**
 * Ответ ученика на экране проверки (ТЗ, разделы 10.2–10.3).
 *
 * Рисует краткий ответ или подполя развёрнутого ответа текстом. Преподаватель выделяет фрагмент
 * мышью — компонент отдаёт событие ``fragment`` с диапазоном в тексте подполя.
 * Фрагменты, по которым уже есть замечания, подсвечиваются.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import type { ReviewAnnotation } from '~/types/api'
import type { ReviewAnswerField } from '~/utils/review'
import { annotationSpans, highlightSegments } from '~/utils/review'
import ReviewImageViewer from '~/components/ReviewImageViewer.vue'

const props = withDefaults(defineProps<{
  fields: ReviewAnswerField[]
  annotations?: ReviewAnnotation[]
  disabled?: boolean
  /** Часть 1: по выделению доступен только комментарий, без снятия баллов. */
  commentOnly?: boolean
  comment?: string | null
  code?: string | null
  codeLanguage?: string | null
  attachments?: Array<{ id: string, filename: string, content_type: string, size: number, url: string }>
  activeAnnotationId?: string | null
}>(), {
  annotations: () => [],
  disabled: false,
  commentOnly: false,
  comment: null,
  code: null,
  codeLanguage: null,
  attachments: () => [],
  activeAnnotationId: null
})

const emit = defineEmits<{
  fragment: [value: { field: string, start: number, end: number, quote: string }]
  region: [value: { attachmentId: string, x: number, y: number, width: number, height: number }]
  hover: [value: string | null]
}>()

const { request, downloadFile } = useApi()
const imageUrls = ref<Record<string, string>>({})
const pinnedAnnotationId = ref<string | null>(null)

/** Заголовки замечаний по ID — для подсказки при наведении. */
const annotationTitles = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const annotation of props.annotations) {
    map[annotation.id] = [annotation.reason, annotation.comment]
      .filter(Boolean)
      .join(' · ') || annotation.criterion_title || 'Замечание'
  }
  return map
})

function segments(field: ReviewAnswerField) {
  return highlightSegments(field.text, annotationSpans(props.annotations, field.label, field.text))
}

function titleFor(ids: string[]): string | undefined {
  if (!ids.length) {
    return undefined
  }
  return ids.map(id => annotationTitles.value[id]).filter(Boolean).join('; ')
}

function codeSegments() {
  return highlightSegments(
    props.code ?? '',
    annotationSpans(props.annotations, '__code__', props.code ?? '')
  )
}

function codeTokens(value: string): Array<{ text: string, kind: 'plain' | 'string' | 'keyword' }> {
  const token = /(["'`])(?:\\.|(?!\1)[^\\\n])*\1|\b(def|class|return|if|else|elif|for|while|in|import|from|as|try|except|finally|with|async|await|function|const|let|var|new|true|false|null|None|True|False)\b/g
  const result: Array<{ text: string, kind: 'plain' | 'string' | 'keyword' }> = []
  let last = 0
  for (const match of value.matchAll(token)) {
    const index = match.index ?? 0
    if (index > last) result.push({ text: value.slice(last, index), kind: 'plain' })
    result.push({ text: match[0], kind: match[1] ? 'string' : 'keyword' })
    last = index + match[0].length
  }
  if (last < value.length) result.push({ text: value.slice(last), kind: 'plain' })
  return result
}

function hoverAnnotation(id: string | null) {
  if (id && pinnedAnnotationId.value !== id) emit('hover', id)
  else if (!pinnedAnnotationId.value) emit('hover', null)
}

function toggleAnnotation(id: string) {
  pinnedAnnotationId.value = pinnedAnnotationId.value === id ? null : id
  emit('hover', pinnedAnnotationId.value)
}

function onCodeMouseUp(event: MouseEvent) {
  if (props.disabled || !props.code) {
    return
  }
  const container = event.currentTarget as HTMLElement | null
  if (!container) {
    return
  }
  const range = selectionRange(container)
  if (range) {
    emit('fragment', { field: '__code__', ...range })
  }
}

function downloadAttachment(attachment: { url: string, filename: string }) {
  void downloadFile(attachment.url, attachment.filename).catch(() => {
    // Родительский экран не должен падать из-за одной недоступной картинки.
  })
}

async function loadImageUrls() {
  const next: Record<string, string> = {}
  for (const attachment of props.attachments) {
    if (!attachment.content_type.startsWith('image/')) {
      continue
    }
    try {
      const blob = await request<Blob>(attachment.url, { responseType: 'blob' })
      next[attachment.id] = URL.createObjectURL(blob)
    } catch {
      // Для картинки останется кнопка скачивания с авторизацией.
    }
  }
  for (const url of Object.values(imageUrls.value)) {
    URL.revokeObjectURL(url)
  }
  imageUrls.value = next
}

watch(
  () => props.attachments.map(item => `${item.id}:${item.url}`).join('|'),
  () => { void loadImageUrls() },
  { immediate: true }
)

onBeforeUnmount(() => {
  for (const url of Object.values(imageUrls.value)) {
    URL.revokeObjectURL(url)
  }
})

watch(() => props.activeAnnotationId, (id) => {
  if (!id) {
    return
  }
  const element = document.querySelector(`[data-annotation-id="${id}"]`)
  element?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
})

/**
 * Считает диапазон выделения относительно текста контейнера подполя.
 * Возвращает ``null``, если выделение пустое или выходит за пределы контейнера.
 */
function selectionRange(container: HTMLElement): { start: number, end: number, quote: string } | null {
  const selection = window.getSelection()
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) {
    return null
  }
  const range = selection.getRangeAt(0)
  if (!container.contains(range.startContainer) || !container.contains(range.endContainer)) {
    return null
  }
  const prefix = range.cloneRange()
  prefix.selectNodeContents(container)
  prefix.setEnd(range.startContainer, range.startOffset)
  const quote = range.toString()
  if (!quote.trim()) {
    return null
  }
  const start = prefix.toString().length
  return { start, end: start + quote.length, quote }
}

function onMouseUp(event: MouseEvent, field: ReviewAnswerField) {
  if (props.disabled) {
    return
  }
  const container = event.currentTarget as HTMLElement | null
  if (!container) {
    return
  }
  const range = selectionRange(container)
  if (range) {
    emit('fragment', { field: field.label, ...range })
  }
}
</script>

<template>
  <div class="space-y-4">
    <div
      v-for="field in fields"
      :key="field.label"
      class="space-y-1"
    >
      <p class="text-sm font-medium text-highlighted">
        {{ field.label }}
      </p>
      <div
        class="rounded-lg border border-default bg-elevated/40 px-3 py-2 text-sm leading-relaxed whitespace-pre-wrap text-toned select-text"
        :class="disabled ? '' : 'cursor-text'"
        @mouseup="onMouseUp($event, field)"
      >
        <template v-if="field.text">
          <span
            v-for="(segment, index) in segments(field)"
            :key="index"
            :class="segment.ids.length
              ? 'rounded bg-warning/25 decoration-warning/60 underline decoration-wavy underline-offset-2'
              : ''"
            :title="titleFor(segment.ids)"
            :data-annotation-id="segment.ids[0] ?? null"
            :tabindex="segment.ids.length ? 0 : undefined"
            :role="segment.ids.length ? 'button' : undefined"
            :aria-label="segment.ids.length ? titleFor(segment.ids) : undefined"
            @mouseenter="segment.ids.length ? hoverAnnotation(segment.ids[0] ?? null) : null"
            @mouseleave="segment.ids.length && !pinnedAnnotationId ? emit('hover', null) : null"
            @click="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
            @keydown.enter.prevent="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
            @keydown.space.prevent="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
          >{{ segment.text }}</span>
        </template>
        <span
          v-else
          class="text-muted"
        >— ответ не дан —</span>
      </div>
    </div>

    <p
      v-if="!fields.length"
      class="text-sm text-muted"
    >
      У этого задания нет структурированного ответа.
    </p>

    <div
      v-if="comment"
      class="space-y-1"
    >
      <p class="text-sm font-medium text-highlighted">
        Комментарий ученика
      </p>
      <div class="rounded-lg border border-default bg-elevated/40 px-3 py-2 text-sm whitespace-pre-wrap text-toned">
        {{ comment }}
      </div>
    </div>

    <div
      v-if="code"
      class="space-y-1"
    >
      <div class="flex items-center gap-2">
        <p class="text-sm font-medium text-highlighted">
          Код ученика
        </p>
        <UBadge
          v-if="codeLanguage"
          :label="codeLanguage"
          color="neutral"
          variant="subtle"
          size="xs"
        />
      </div>
      <pre
        class="overflow-auto rounded-lg border border-default bg-elevated/40 px-3 py-2 text-xs leading-relaxed text-toned whitespace-pre-wrap select-text"
        :class="disabled ? '' : 'cursor-text'"
        @mouseup="onCodeMouseUp"
      ><code><template
        v-for="(segment, index) in codeSegments()"
        :key="index"
      ><template
        v-for="(token, tokenIndex) in codeTokens(segment.text)"
        :key="`${index}-${tokenIndex}`"
      ><span
        :class="[segment.ids.length
          ? 'rounded bg-warning/25 decoration-warning/60 underline decoration-wavy underline-offset-2'
          : '', token.kind === 'string' ? 'text-amber-400' : token.kind === 'keyword' ? 'text-sky-400' : '']"
        :title="titleFor(segment.ids)"
        :data-annotation-id="segment.ids[0] ?? null"
        :tabindex="segment.ids.length ? 0 : undefined"
        :role="segment.ids.length ? 'button' : undefined"
        :aria-label="segment.ids.length ? titleFor(segment.ids) : undefined"
        @mouseenter="segment.ids.length ? hoverAnnotation(segment.ids[0] ?? null) : null"
        @mouseleave="segment.ids.length && !pinnedAnnotationId ? emit('hover', null) : null"
        @click="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
        @keydown.enter.prevent="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
        @keydown.space.prevent="segment.ids.length ? toggleAnnotation(segment.ids[0]!) : null"
      >{{ token.text }}</span></template></template></code></pre>
    </div>

    <div
      v-if="attachments.length"
      class="space-y-2"
    >
      <p class="text-sm font-medium text-highlighted">
        Прикреплённые файлы
      </p>
      <div class="space-y-2">
        <button
          v-for="attachment in attachments"
          :key="attachment.id"
          type="button"
          class="flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-primary hover:bg-elevated/60"
          @click="downloadAttachment(attachment)"
        >
          <UIcon
            :name="attachment.content_type.startsWith('image/') ? 'i-lucide-image' : 'i-lucide-file'"
            class="size-4 shrink-0"
          />
          <span class="truncate">{{ attachment.filename }}</span>
          <span class="shrink-0 text-xs text-muted">{{ Math.max(1, Math.round(attachment.size / 1024)) }} КБ</span>
        </button>
      </div>
      <div class="space-y-3">
        <ReviewImageViewer
          v-for="attachment in attachments.filter(item => item.content_type.startsWith('image/'))"
          :key="`img-${attachment.id}`"
          :src="imageUrls[attachment.id] ?? ''"
          :filename="attachment.filename"
          :attachment-id="attachment.id"
          :annotations="annotations"
          :disabled="disabled"
          :active-id="activeAnnotationId"
          @region="emit('region', $event)"
          @hover="emit('hover', $event)"
        />
      </div>
    </div>

    <p
      v-else-if="!disabled"
      class="text-xs text-muted"
    >
      {{ commentOnly
        ? 'Выделите фрагмент ответа, чтобы оставить комментарий.'
        : 'Выделите фрагмент ответа, чтобы снять балл и оставить замечание.' }}
    </p>
  </div>
</template>
