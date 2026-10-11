<script setup lang="ts">
/** Вступление ученика в группу по инвайт-коду. */
const open = defineModel<boolean>('open', { default: false })
const emit = defineEmits<{ joined: [] }>()

const api = useGroupsApi()
const toast = useToast()

const inviteCode = ref('')
const loading = ref(false)
const errorMessage = ref('')

watch(open, (value) => {
  if (value) {
    inviteCode.value = ''
    errorMessage.value = ''
  }
})

async function join() {
  errorMessage.value = ''
  const code = inviteCode.value.trim()
  if (code.length < 4) {
    errorMessage.value = 'Введите инвайт-код (минимум 4 символа)'
    return
  }
  loading.value = true
  try {
    const res = await api.join(code)
    toast.add({ title: res.message, color: 'success' })
    emit('joined')
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось вступить в группу')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Вступить в группу"
    description="Введите инвайт-код, который выдал преподаватель."
    :ui="{ content: 'sm:max-w-md' }"
  >
    <template #body>
      <form
        class="space-y-4"
        @submit.prevent="join"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Инвайт-код"
          name="invite_code"
          required
        >
          <UInput
            v-model="inviteCode"
            placeholder="например, aBc123"
            icon="i-lucide-ticket"
            autofocus
            class="w-full font-mono"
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
          label="Вступить"
          icon="i-lucide-log-in"
          color="primary"
          :loading="loading"
          @click="join"
        />
      </div>
    </template>
  </UModal>
</template>
