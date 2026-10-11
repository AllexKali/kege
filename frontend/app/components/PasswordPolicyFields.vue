<script setup lang="ts">
import type { PasswordPolicy } from '~/types/api'

/**
 * Набор полей для задания критериев генерации пароля.
 * Работает как `v-model` с объектом PasswordPolicy.
 */
const props = defineProps<{ modelValue: PasswordPolicy }>()
const emit = defineEmits<{ 'update:modelValue': [PasswordPolicy] }>()

const local = reactive<PasswordPolicy>({ ...props.modelValue })

watch(local, () => emit('update:modelValue', { ...local }), { deep: true })

const presets: { label: string, value: PasswordPolicy }[] = [
  {
    label: 'Простой',
    value: { length: 8, digits: true, lowercase: true, uppercase: false, symbols: false }
  },
  {
    label: 'Стандартный',
    value: { length: 10, digits: true, lowercase: true, uppercase: true, symbols: false }
  },
  {
    label: 'Надёжный',
    value: { length: 14, digits: true, lowercase: true, uppercase: true, symbols: true }
  }
]

function applyPreset(preset: PasswordPolicy) {
  Object.assign(local, preset)
}
</script>

<template>
  <div class="space-y-3">
    <div class="flex flex-wrap items-center gap-2">
      <span class="text-sm text-muted">Пресет:</span>
      <UButton
        v-for="preset in presets"
        :key="preset.label"
        :label="preset.label"
        size="xs"
        color="neutral"
        variant="subtle"
        @click="applyPreset(preset.value)"
      />
    </div>

    <UFormField label="Длина пароля">
      <UInputNumber
        v-model="local.length"
        :min="6"
        :max="64"
        class="w-40"
      />
    </UFormField>

    <div class="grid grid-cols-2 gap-x-4 gap-y-2">
      <UCheckbox
        v-model="local.digits"
        label="Цифры (0-9)"
      />
      <UCheckbox
        v-model="local.lowercase"
        label="Строчные (a-z)"
      />
      <UCheckbox
        v-model="local.uppercase"
        label="Заглавные (A-Z)"
      />
      <UCheckbox
        v-model="local.symbols"
        label="Спецсимволы"
      />
    </div>
  </div>
</template>
