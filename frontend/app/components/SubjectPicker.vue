<script setup lang="ts">
import type { Subject } from '~/types/api'

/**
 * Список предметов с отметками (Этап 1).
 *
 * Используется при создании учителя и при изменении его набора предметов.
 * `v-model` — массив кодов предметов.
 */
const model = defineModel<string[]>({ default: () => [] })

defineProps<{ disabled?: boolean }>()

const api = useSubjectsApi()

const subjects = ref<Subject[]>([])
const loading = ref(false)
const errorMessage = ref('')

onMounted(load)

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    subjects.value = await api.list()
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы')
  } finally {
    loading.value = false
  }
}

function isChecked(code: string): boolean {
  return model.value.includes(code)
}

function toggle(code: string) {
  model.value = isChecked(code)
    ? model.value.filter(item => item !== code)
    : [...model.value, code]
}
</script>

<template>
  <div class="space-y-2">
    <div
      v-if="loading"
      class="flex items-center gap-2 text-sm text-muted"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-4 animate-spin"
      />
      Загрузка предметов…
    </div>

    <UAlert
      v-else-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
    />

    <template v-else>
      <div class="flex flex-wrap gap-x-5 gap-y-2">
        <UCheckbox
          v-for="subject in subjects"
          :key="subject.code"
          :model-value="isChecked(subject.code)"
          :label="subject.name"
          :disabled="disabled"
          @update:model-value="toggle(subject.code)"
        />
      </div>
      <p
        v-if="!subjects.length"
        class="text-sm text-muted"
      >
        Нет доступных предметов.
      </p>
    </template>
  </div>
</template>
