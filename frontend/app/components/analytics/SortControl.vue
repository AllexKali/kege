<script setup lang="ts">
/** Компактный контрол сортировки графика/таблицы (только представление). */
const props = withDefaults(defineProps<{
  modelValue: string
  options: Array<{ label: string, value: string }>
  label?: string
  ariaLabel?: string
}>(), {
  label: 'Сортировка',
  ariaLabel: undefined
})

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void
}>()

function onChange(event: Event) {
  emit('update:modelValue', (event.target as HTMLSelectElement).value)
}
</script>

<template>
  <label class="inline-flex items-center gap-2 text-xs text-muted">
    <span>{{ label }}</span>
    <select
      :value="modelValue"
      class="rounded-lg border border-default bg-default px-2 py-1.5 text-sm text-default focus-visible:outline-2 focus-visible:outline-primary"
      :aria-label="props.ariaLabel ?? label"
      @change="onChange"
    >
      <option
        v-for="option in options"
        :key="option.value"
        :value="option.value"
      >
        {{ option.label }}
      </option>
    </select>
  </label>
</template>
