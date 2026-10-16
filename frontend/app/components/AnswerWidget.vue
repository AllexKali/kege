<script setup lang="ts">
/**
 * Точка входа для виджетов Части 1 (ТЗ, раздел 5).
 *
 * По `answer_type` задания выбирает нужный виджет; для `text`/`table` и
 * неизвестных типов откатывается на обычный ввод строки. Компоненты-виджеты
 * регистрируются Nuxt автоматически (папка `app/components`).
 *
 * Для заданий 25–27 информатики табличный ввод реализован отдельно
 * (`AnswerTable.vue`) — он подключается на странице прохождения.
 */
import { computed } from 'vue'

const props = withDefaults(defineProps<{
  modelValue: string
  answerType?: string
  spec?: Record<string, unknown> | null
  disabled?: boolean
  readonly?: boolean
}>(), {
  answerType: 'text',
  spec: null,
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const type = computed(() => props.answerType || 'text')

function update(value: string) {
  emit('update:modelValue', value)
}
</script>

<template>
  <AnswerMatching
    v-if="type === 'matching' || type === 'gap_table'"
    :model-value="modelValue"
    :spec="spec"
    :disabled="disabled"
    :readonly="readonly"
    @update:model-value="update"
  />
  <AnswerSequenceOrder
    v-else-if="type === 'sequence_order'"
    :model-value="modelValue"
    :spec="spec"
    :disabled="disabled"
    :readonly="readonly"
    @update:model-value="update"
  />
  <AnswerMultiSelect
    v-else-if="type === 'multi_select'"
    :model-value="modelValue"
    :spec="spec"
    :disabled="disabled"
    :readonly="readonly"
    @update:model-value="update"
  />
  <AnswerShortText
    v-else
    :model-value="modelValue"
    :disabled="disabled"
    :readonly="readonly"
    @update:model-value="update"
  />
</template>
