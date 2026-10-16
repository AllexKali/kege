<script setup lang="ts">
import type { ImportVariantJsonResponse } from '~/types/api'

/**
 * Модалка импорта варианта из файла обмена `kege-variant/1` (ТЗ, раздел 8).
 *
 * Преподаватель вставляет JSON или выбирает файл; документ проверяется локально
 * (`parseVariantDocument`) и только потом уходит в `POST /variants/import-json`.
 */
const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{ imported: [ImportVariantJsonResponse] }>()

const api = useConstructorApi()
const toast = useToast()

const text = ref('')
const fileName = ref('')
const loading = ref(false)
const errorMessage = ref('')
const validationErrors = ref<string[]>([])

watch(open, (value) => {
  if (value) {
    text.value = ''
    fileName.value = ''
    errorMessage.value = ''
    validationErrors.value = []
  }
})

async function pickFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) {
    return
  }
  fileName.value = file.name
  text.value = await file.text()
  validationErrors.value = []
  errorMessage.value = ''
}

async function submit() {
  errorMessage.value = ''
  validationErrors.value = []

  const parsed = parseVariantDocument(text.value)
  if (!parsed.ok || !parsed.document) {
    validationErrors.value = parsed.errors
    return
  }

  loading.value = true
  try {
    const res = await api.importVariant(parsed.document as unknown as Record<string, unknown>)
    toast.add({
      title: 'Вариант импортирован',
      description: `«${res.title}» · заданий: ${res.tasks_count}, условий: ${res.stimuli_count}`,
      color: 'success'
    })
    emit('imported', res)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(
      err,
      'Не удалось импортировать вариант из JSON. Проверьте формат и предмет.'
    )
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Импорт варианта из JSON"
    description="Формат обмена kege-variant/1: задания, общие условия и параметры проверки."
    :close="!loading"
    :dismissible="!loading"
    :ui="{ content: 'max-w-3xl' }"
  >
    <template #body>
      <form
        class="space-y-4"
        @submit.prevent="submit"
      >
        <UAlert
          color="info"
          variant="subtle"
          icon="i-lucide-info"
          title="Что загружается"
          description="Стимулы (общие условия) и задания с разметкой ответа. Предмет и структура проверяются по профилю предмета."
        />

        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UAlert
          v-if="validationErrors.length"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          title="Файл не прошёл проверку"
        >
          <ul class="ml-4 list-disc space-y-1 text-sm">
            <li
              v-for="(message, index) in validationErrors"
              :key="index"
            >
              {{ message }}
            </li>
          </ul>
        </UAlert>

        <UFormField
          label="Файл JSON"
          name="file"
          hint="Необязательно"
        >
          <input
            type="file"
            accept="application/json,.json"
            :disabled="loading"
            class="block w-full text-sm text-toned file:mr-3 file:rounded-md file:border-0 file:bg-elevated file:px-3 file:py-2 file:text-sm"
            @change="pickFile"
          >
          <template
            v-if="fileName"
            #hint
          >
            <span class="text-xs text-muted">{{ fileName }}</span>
          </template>
        </UFormField>

        <UFormField
          label="Или вставьте JSON"
          name="json"
        >
          <UTextarea
            v-model="text"
            :rows="12"
            :disabled="loading"
            placeholder="{ &quot;format&quot;: &quot;kege-variant/1&quot;, &quot;subject&quot;: &quot;history&quot;, &quot;title&quot;: &quot;…&quot;, &quot;tasks&quot;: [ … ] }"
            class="w-full font-mono text-xs"
          />
        </UFormField>
      </form>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          :disabled="loading"
          @click="open = false"
        />
        <UButton
          label="Импортировать"
          icon="i-lucide-upload"
          color="primary"
          :loading="loading"
          :disabled="!text.trim()"
          @click="submit"
        />
      </div>
    </template>
  </UModal>
</template>
