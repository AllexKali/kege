<script setup lang="ts">
/**
 * Виджет «множественный выбор» (ист. 6, 12; общ. 1, 2, 4…).
 *
 * Ученик отмечает несколько вариантов. Ответ — цифры отмеченных вариантов,
 * отсортированные по возрастанию; стратегия `set` сравнивает множества,
 * поэтому порядок кликов не важен.
 */
import { computed } from 'vue'

import { isDigitChosen, specOptions, toggleDigit } from '../utils/answerWidgets'

const props = withDefaults(defineProps<{
  modelValue: string
  spec?: Record<string, unknown> | null
  disabled?: boolean
  readonly?: boolean
}>(), {
  spec: null,
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const options = computed(() => specOptions(props.spec as never))
const revealCount = computed(() => Boolean((props.spec as Record<string, unknown> | null)?.reveal_count))

function toggle(optionIndex: number) {
  emit('update:modelValue', toggleDigit(props.modelValue, String(optionIndex + 1)))
}

function checked(optionIndex: number): boolean {
  return isDigitChosen(props.modelValue, String(optionIndex + 1))
}
</script>

<template>
  <div class="space-y-2">
    <p
      v-if="revealCount"
      class="text-xs text-gray-500"
    >
      Отметьте все верные варианты.
    </p>
    <label
      v-for="(option, optionIndex) in options"
      :key="optionIndex"
      class="flex cursor-pointer items-start gap-3 rounded-md border border-gray-200 px-3 py-2 hover:bg-gray-50"
      :class="{ 'bg-primary-50 border-primary': checked(optionIndex) }"
    >
      <input
        type="checkbox"
        class="mt-0.5"
        :checked="checked(optionIndex)"
        :disabled="disabled || readonly"
        @change="toggle(optionIndex)"
      >
      <span class="text-sm">{{ option }}</span>
    </label>
  </div>
</template>
