<script setup lang="ts">
import type { ImportVariantResponse } from '~/types/api'

/** Модалка импорта варианта (КИМ) с kompege.ru по номеру. */
const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{ imported: [ImportVariantResponse] }>()

const api = useVariantsApi()
const toast = useToast()

const kim = ref<number | null>(null)
const title = ref('')
const isPublic = ref(false)
const refresh = ref(false)
const loading = ref(false)
const errorMessage = ref('')

watch(open, (value) => {
  if (value) {
    kim.value = null
    title.value = ''
    isPublic.value = false
    refresh.value = false
    errorMessage.value = ''
  }
})

async function submit() {
  errorMessage.value = ''
  if (kim.value === null || kim.value === undefined || String(kim.value).trim() === '') {
    errorMessage.value = 'Укажите номер варианта (КИМ)'
    return
  }
  const number = Number(kim.value)
  if (Number.isNaN(number)) {
    errorMessage.value = 'Номер варианта должен быть числом'
    return
  }
  if (!Number.isFinite(number) || number <= 0) {
    errorMessage.value = 'Номер варианта должен быть положительным числом'
    return
  }
  // Проверяем, что это целое число
  if (!Number.isInteger(number)) {
    errorMessage.value = 'Номер варианта должен быть целым числом'
    return
  }

  loading.value = true
  try {
    const wasRefresh = refresh.value
    const res = await api.import(number, title.value.trim() || undefined, isPublic.value, refresh.value)
    if (res.already_existed) {
      toast.add({
        title: wasRefresh ? 'Вариант обновлён' : 'Этот вариант уже был импортирован',
        description: `«${res.title}» — заданий: ${res.tasks_count}`,
        color: wasRefresh ? 'success' : 'info'
      })
    } else {
      toast.add({
        title: 'Вариант импортирован',
        description: `«${res.title}» — заданий: ${res.tasks_count}`,
        color: 'success'
      })
    }
    emit('imported', res)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(
      err,
      'Не удалось импортировать вариант. Проверьте номер и соединение с kompege.ru.'
    )
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Импорт варианта (КИМ)"
    description="Укажите номер варианта с kompege.ru — он будет скачан целиком вместе со всеми заданиями и файлами."
    :close="!loading"
    :dismissible="!loading"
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
          title="Как найти номер"
          description="Номер КИМ указан в адресе открытого варианта на kompege.ru (например, kompege.ru/variant/56789)."
        />

        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Номер варианта (КИМ)"
          name="kim"
          required
        >
          <UInput
            v-model.number="kim"
            type="number"
            placeholder="Например, 56789 или 25221507"
            :disabled="loading"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Название варианта"
          name="title"
          hint="Необязательно"
          description="Оставьте пустым — подставим название с kompege.ru («description»)."
        >
          <UInput
            v-model="title"
            type="text"
            maxlength="255"
            placeholder="Например, Домашнее задание №5"
            :disabled="loading"
            class="w-full"
          />
        </UFormField>

        <UCheckbox
          v-model="isPublic"
          label="Сделать общим (виден всем учителям)"
          description="Снимите галочку, чтобы вариант был личным — его увидите только вы."
          :disabled="loading"
        />

        <UCheckbox
          v-model="refresh"
          label="Обновить существующий вариант (refresh)"
          description="Если вариант с этим КИМ уже есть — заново скачать задачи/текст/ответы с kompege.ru и обновить их."
          :disabled="loading"
        />

        <p
          v-if="loading"
          class="flex items-center gap-2 text-sm text-muted"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-4 animate-spin"
          />
          Скачиваем вариант с kompege.ru — это может занять несколько секунд…
        </p>
      </form>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          :disabled="loading"
          @click="open = false"
        />
        <UButton
          label="Импортировать"
          icon="i-lucide-download"
          color="primary"
          :loading="loading"
          @click="submit"
        />
      </div>
    </template>
  </UModal>
</template>
