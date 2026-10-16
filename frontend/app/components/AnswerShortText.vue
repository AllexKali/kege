<script setup lang="ts">
/**
 * Краткий ответ: обычный ввод строки (short_text, а также легаси text/table).
 *
 * Текст передаётся как есть; нормализацию (регистр, «ё = е», пунктуация)
 * выполняет backend перед сравнением (`normalize_short_text`).
 */
const props = withDefaults(defineProps<{
  modelValue: string
  placeholder?: string
  disabled?: boolean
  readonly?: boolean
}>(), {
  placeholder: 'Введите ответ',
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

function onInput(event: Event) {
  emit('update:modelValue', (event.target as HTMLInputElement).value)
}
</script>

<template>
  <input
    type="text"
    class="w-full rounded-md border border-gray-300 bg-white px-3 py-2 text-sm disabled:bg-gray-100"
    :value="props.modelValue"
    :placeholder="placeholder"
    :disabled="disabled || readonly"
    @input="onInput"
  >
</template>
