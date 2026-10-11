<script setup lang="ts">
import type { GroupResponse } from '~/types/api'

/** Модалка создания новой группы или переименования существующей. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ group?: GroupResponse | null }>()
const emit = defineEmits<{ saved: [GroupResponse] }>()

const api = useGroupsApi()
const toast = useToast()

const name = ref('')
const loading = ref(false)
const errorMessage = ref('')

const isEdit = computed(() => Boolean(props.group))

watch(open, (value) => {
  if (value) {
    name.value = props.group?.name ?? ''
    errorMessage.value = ''
  }
})

async function save() {
  errorMessage.value = ''
  const trimmed = name.value.trim()
  if (trimmed.length < 2) {
    errorMessage.value = 'Название должно содержать минимум 2 символа'
    return
  }
  loading.value = true
  try {
    const saved = props.group
      ? await api.rename(props.group.id, trimmed)
      : await api.create(trimmed)
    toast.add({
      title: isEdit.value ? 'Группа переименована' : 'Группа создана',
      description: `«${saved.name}»`,
      color: 'success'
    })
    emit('saved', saved)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить группу')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Переименовать группу' : 'Новая группа'"
    :description="isEdit
      ? 'Новое название группы увидят все её участники.'
      : 'После создания вы получите инвайт-код для приглашения учеников.'"
  >
    <template #body>
      <form
        class="space-y-4"
        @submit.prevent="save"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Название группы"
          name="name"
          required
        >
          <UInput
            v-model="name"
            placeholder="11 класс, информатика"
            icon="i-lucide-users-round"
            autofocus
            class="w-full"
          />
        </UFormField>
      </form>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          :label="isEdit ? 'Сохранить' : 'Создать группу'"
          :icon="isEdit ? 'i-lucide-check' : 'i-lucide-plus'"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
