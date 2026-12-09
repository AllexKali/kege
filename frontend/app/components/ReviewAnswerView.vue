<script setup lang="ts">
/**
 * Ответ ученика на экране проверки Части 2 (ТЗ, разделы 10.2–10.3).
 *
 * Рисует подполя развёрнутого ответа текстом. Преподаватель выделяет фрагмент
 * мышью — компонент отдаёт событие ``fragment`` с диапазоном в тексте подполя.
 * Фрагменты, по которым уже есть замечания, подсвечиваются.
 */
import { computed } from 'vue'

import type { ReviewAnnotation } from '~/types/api'
import type { ReviewAnswerField } from '~/utils/review'
import { annotationSpans, highlightSegments } from '~/utils/review'

const props = withDefaults(defineProps<{
  fields: ReviewAnswerField[]
  annotations?: ReviewAnnotation[]
  disabled?: boolean
  comment?: string | null
  code?: string | null
  codeLanguage?: string | null
  attachments?: Array<{ id: string, filename: string, content_type: string, size: number, url: string }>
}>(), {
  annotations: () => [],
  disabled: false,
  comment: null,
  code: null,
  codeLanguage: null,
  attachments: () => []
})

const emit = defineEmits<{
  fragment: [value: { field: string, start: number, end: number, quote: string }]
}>()

/** Заголовки замечаний по ID — для подсказки при наведении. */
const annotationTitles = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const annotation of props.annotations) {
    map[annotation.id] = annotation.reason || annotation.criterion_title || 'Замечание'
  }
  return map
})

function segments(field: ReviewAnswerField) {
  return highlightSegments(field.text, annotationSpans(props.annotations, field.label))
}

function titleFor(ids: string[]): string | undefined {
  if (!ids.length) {
    return undefined
  }
  return ids.map(id => annotationTitles.value[id]).filter(Boolean).join('; ')
}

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

    <div v-if="comment" class="space-y-1">
      <p class="text-sm font-medium text-highlighted">
        Комментарий ученика
      </p>
      <div class="rounded-lg border border-default bg-elevated/40 px-3 py-2 text-sm whitespace-pre-wrap text-toned">
        {{ comment }}
      </div>
    </div>

    <div v-if="code" class="space-y-1">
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
      <pre class="overflow-auto rounded-lg border border-default bg-elevated/40 px-3 py-2 text-xs leading-relaxed text-toned"><code>{{ code }}</code></pre>
    </div>

    <div v-if="attachments.length" class="space-y-2">
      <p class="text-sm font-medium text-highlighted">
        Прикреплённые файлы
      </p>
      <div class="space-y-2">
        <a
          v-for="attachment in attachments"
          :key="attachment.id"
          :href="attachment.url"
          target="_blank"
          rel="noopener noreferrer"
          class="flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-primary hover:bg-elevated/60"
        >
          <UIcon
            :name="attachment.content_type.startsWith('image/') ? 'i-lucide-image' : 'i-lucide-file'"
            class="size-4 shrink-0"
          />
          <span class="truncate">{{ attachment.filename }}</span>
          <span class="shrink-0 text-xs text-muted">{{ Math.max(1, Math.round(attachment.size / 1024)) }} КБ</span>
        </a>
      </div>
      <div class="grid gap-3 sm:grid-cols-2">
        <a
          v-for="attachment in attachments.filter(item => item.content_type.startsWith('image/'))"
          :key="`img-${attachment.id}`"
          :href="attachment.url"
          target="_blank"
          rel="noopener noreferrer"
          class="block overflow-hidden rounded-lg border border-default bg-elevated/20"
        >
          <img
            :src="attachment.url"
            :alt="attachment.filename"
            class="max-h-80 w-full object-contain"
            loading="lazy"
          >
        </a>
      </div>
    </div>

    <p
      v-else-if="!disabled"
      class="text-xs text-muted"
    >
      Выделите фрагмент ответа, чтобы снять балл и оставить замечание.
    </p>
  </div>
</template>
