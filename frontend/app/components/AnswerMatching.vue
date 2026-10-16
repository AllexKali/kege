<script setup lang="ts">
/**
 * Виджет «соответствие» / «таблица с пропусками» (ист. 1, 3, 4, 5, 7).
 *
 * Каждой строке (метке) соответствует один выпадающий список вариантов.
 * Ответ собирается в строку цифр «позиция в позицию»: для каждой строки —
 * номер выбранного варианта (1-based), как ожидает стратегия `positional`
 * (`app/core/grading.py`). Пустые строки в ответ не попадают.
 */
import { computed } from 'vue'

import { joinDigits, specOptions, specRows } from '../utils/answerWidgets'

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

const rows = computed(() => specRows(props.spec as never))
const options = computed(() => specOptions(props.spec as never))

/** Номер выбранного варианта для строки ('' — не выбрано). */
function selected(rowIndex: number): string {
  const digit = String(props.modelValue ?? '')[rowIndex] ?? ''
  return digit
}

function choose(rowIndex: number, event: Event) {
  const target = event.target as HTMLSelectElement
  const values = rows.value.map((_, index) =>
    index === rowIndex ? target.value : selected(index)
  )
  emit('update:modelValue', joinDigits(values))
}
</script>

<template>
  <div class="space-y-2">
    <div
      v-for="(row, rowIndex) in rows"
      :key="rowIndex"
      class="flex items-center gap-3"
    >
      <span class="w-10 shrink-0 text-center font-medium">{{ row }}</span>
      <select
        class="min-w-0 flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm disabled:bg-gray-100"
        :value="selected(rowIndex)"
        :disabled="disabled || readonly"
        :aria-label="`Ответ для строки ${row}`"
        @change="choose(rowIndex, $event)"
      >
        <option value="">
          —
        </option>
        <option
          v-for="(option, optionIndex) in options"
          :key="optionIndex"
          :value="String(optionIndex + 1)"
        >
          {{ option }}
        </option>
      </select>
    </div>
  </div>
</template>
