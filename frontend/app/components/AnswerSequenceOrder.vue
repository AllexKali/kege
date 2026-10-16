<script setup lang="ts">
/**
 * Виджет «установление последовательности» (ист. 2; общ. 5…).
 *
 * Ученик переставляет элементы по порядку. Ответ — строка цифр, где цифра на
 * позиции `i` — номер изначального элемента (1-based), вставшего на место `i`.
 * Такой же формат сравнивает стратегия `positional`.
 */
import { computed } from 'vue'

import { joinDigits, moveItem, normalizeDigits, specItems } from '../utils/answerWidgets'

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

const items = computed(() => specItems(props.spec as never))

/** Текущий порядок как массив номеров (1..N). */
const order = computed<number[]>(() => {
  const count = items.value.length
  const identity = Array.from({ length: count }, (_, index) => index + 1)
  const given = normalizeDigits(props.modelValue)
  if (given.length !== count) {
    return identity
  }
  const parsed = given.split('').map(char => Number(char))
  const isPermutation
    = parsed.every(number => number >= 1 && number <= count)
      && new Set(parsed).size === count
  return isPermutation ? parsed : identity
})

function move(from: number, delta: number) {
  const next = moveItem(order.value, from, from + delta)
  emit('update:modelValue', joinDigits(next))
}

function labelFor(itemIndex: number): string {
  return items.value[itemIndex - 1] ?? ''
}
</script>

<template>
  <ol class="space-y-2">
    <li
      v-for="(itemIndex, position) in order"
      :key="itemIndex"
      class="flex items-center gap-3 rounded-md border border-gray-200 bg-white px-3 py-2"
    >
      <span class="w-6 shrink-0 text-center text-sm text-gray-500">{{ position + 1 }}.</span>
      <span class="min-w-0 flex-1 text-sm">{{ labelFor(itemIndex) }}</span>
      <div class="flex shrink-0 gap-1">
        <button
          type="button"
          class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
          :disabled="disabled || readonly || position === 0"
          :aria-label="`Поднять «${labelFor(itemIndex)}»`"
          @click="move(position, -1)"
        >
          ↑
        </button>
        <button
          type="button"
          class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
          :disabled="disabled || readonly || position === order.length - 1"
          :aria-label="`Опустить «${labelFor(itemIndex)}»`"
          @click="move(position, 1)"
        >
          ↓
        </button>
      </div>
    </li>
  </ol>
</template>
