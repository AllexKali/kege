<script setup lang="ts">
/**
 * Виджет развёрнутого ответа (Часть 2, ТЗ раздел 9.1).
 *
 * Рисует подполя из `answer_spec.fields`:
 * * `text` — многострочное поле с ограничением длины;
 * * `list` — список повторяющихся полей (суждения, примеры, аргументы);
 * * `tree` — редактор сложного плана «пункты и подпункты».
 *
 * Значение — объект «подпись подполя → текст/список/план». Backend хранит его
 * в `StudentAnswer.payload`, а текстовый предпросмотр — в `user_answer`.
 * Критерии проверки ученику не показываются (ТЗ, раздел 9.1).
 */
import { computed } from 'vue'

import type { ExtendedAnswer, PlanPoint } from '../utils/answerWidgets'
import { extendedFields, normalizeExtendedAnswer } from '../utils/answerWidgets'
import { looksLikeHtml } from '../utils/richText'

const props = withDefaults(defineProps<{
  modelValue?: Record<string, unknown> | null
  spec?: Record<string, unknown> | null
  disabled?: boolean
  readonly?: boolean
}>(), {
  modelValue: null,
  spec: null,
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: ExtendedAnswer]
}>()

const fields = computed(() => extendedFields(props.spec as never))
const value = computed<ExtendedAnswer>(() => normalizeExtendedAnswer(props.spec as never, props.modelValue))

function update(patch: ExtendedAnswer) {
  emit('update:modelValue', { ...value.value, ...patch })
}

function textValue(label: string): string {
  const raw = value.value[label]
  return typeof raw === 'string' ? raw : ''
}

function listValue(label: string): string[] {
  const raw = value.value[label]
  return Array.isArray(raw) && (raw.length === 0 || typeof raw[0] === 'string')
    ? (raw as string[])
    : []
}

function planValue(label: string): PlanPoint[] {
  const raw = value.value[label]
  return Array.isArray(raw) && (raw.length === 0 || typeof raw[0] === 'object')
    ? (raw as PlanPoint[])
    : []
}

function setText(label: string, text: string) {
  update({ [label]: text })
}

function setList(label: string, items: string[]) {
  update({ [label]: items })
}

function addListItem(label: string) {
  setList(label, [...listValue(label), ''])
}

function removeListItem(label: string, index: number) {
  const next = [...listValue(label)]
  next.splice(index, 1)
  setList(label, next)
}

function setListItem(label: string, index: number, text: string) {
  const next = [...listValue(label)]
  next[index] = text
  setList(label, next)
}
</script>

<template>
  <div class="space-y-4">
    <div
      v-for="field in fields"
      :key="field.label"
      class="space-y-2"
    >
      <label class="block text-sm font-medium text-highlighted">{{ field.label }}</label>

      <!-- Многострочный текст (rich-редактор, как в условии задания) -->
      <template v-if="field.type === 'text'">
        <template v-if="readonly || disabled">
          <div
            v-if="looksLikeHtml(textValue(field.label))"
            class="min-h-16 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm"
          >
            <TaskHtml :html="textValue(field.label)" />
          </div>
          <div
            v-else
            class="min-h-16 whitespace-pre-wrap rounded-md border border-gray-300 bg-white px-3 py-2 text-sm"
          >
            {{ textValue(field.label) }}
          </div>
        </template>
        <RichTextEditor
          v-else
          :model-value="textValue(field.label)"
          :max-length="field.max_length ?? undefined"
          :placeholder="`${field.label}…`"
          :aria-label="field.label"
          compact
          @update:model-value="setText(field.label, $event)"
        />
      </template>

      <!-- Список развёрнутых пунктов -->
      <template v-else-if="field.type === 'list'">
        <div
          v-for="(item, index) in listValue(field.label)"
          :key="index"
          class="flex items-start gap-2"
        >
          <textarea
            class="min-w-0 flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm disabled:bg-gray-100"
            :value="item"
            :maxlength="field.max_length ?? undefined"
            :disabled="disabled || readonly"
            :aria-label="`${field.label} ${index + 1}`"
            rows="2"
            @input="setListItem(field.label, index, ($event.target as HTMLTextAreaElement).value)"
          />
          <button
            v-if="!readonly"
            type="button"
            class="shrink-0 rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
            :disabled="disabled"
            :aria-label="`Удалить ${field.label} ${index + 1}`"
            @click="removeListItem(field.label, index)"
          >
            ✕
          </button>
        </div>
        <div
          v-if="!listValue(field.label).length"
          class="text-xs text-gray-500"
        >
          Добавьте хотя бы один пункт.
        </div>
        <button
          v-if="!readonly"
          type="button"
          class="rounded-md border border-gray-300 px-3 py-2 text-sm disabled:opacity-40"
          :disabled="disabled"
          :aria-label="`Добавить: ${field.label}`"
          @click="addListItem(field.label)"
        >
          + добавить
        </button>
      </template>

      <!-- Сложный план -->
      <template v-else>
        <AnswerPlanEditor
          :model-value="planValue(field.label)"
          :disabled="disabled"
          :readonly="readonly"
          @update:model-value="update({ [field.label]: $event })"
        />
      </template>
    </div>

    <p
      v-if="!fields.length"
      class="text-sm text-gray-500"
    >
      Для этого задания не заданы подполя ответа.
    </p>
  </div>
</template>
