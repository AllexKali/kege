<script setup lang="ts">
import type { UserResponse } from '~/types/api'

const props = defineProps<{
  user: UserResponse | null
}>()

const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{
  saved: []
}>()

const api = useUsersApi()
const toast = useToast()

const form = reactive({
  username: ''
})

const loading = ref(false)

watch(open, (isOpen) => {
  if (isOpen && props.user) {
    form.username = props.user.username
    loading.value = false
  }
})

async function onSubmit() {
  if (!props.user) {
    return
  }

  const username = form.username.trim()
  if (!username) {
    toast.add({ title: 'Укажите логин', color: 'error' })
    return
  }
  if (username === props.user.username) {
    open.value = false
    return
  }

  loading.value = true
  try {
    await api.update(props.user.id, { username })
    toast.add({ title: 'Логин изменён', color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    toast.add({ title: 'Не удалось изменить логин', description: apiErrorMessage(err), color: 'error' })
  } finally {
    loading.value = false
  }
}

function onClose() {
  open.value = false
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Изменить логин"
  >
    <template #body>
      <UForm
        :state="form"
        class="space-y-4"
        @submit="onSubmit"
      >
        <UFormField
          label="Новый логин"
          name="username"
          required
        >
          <UInput
            v-model="form.username"
            autocomplete="off"
          />
        </UFormField>

        <div class="flex justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="onClose"
          />
          <UButton
            type="submit"
            label="Сохранить"
            color="primary"
            :loading="loading"
          />
        </div>
      </UForm>
    </template>
  </UModal>
</template>
