<script setup lang="ts">
import type { PasswordPolicy } from '~/types/api'

/** Сброс пароля ученику: вручную или генерация по критериям. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ student: { id: string, username: string } | null }>()
const emit = defineEmits<{ saved: [{ username: string, password: string | null }[]] }>()

const api = useUsersApi()
const toast = useToast()

const policy = ref<PasswordPolicy>({ length: 10, digits: true, lowercase: true, uppercase: true, symbols: false })
const password = ref('')
const loading = ref(false)
const errorMessage = ref('')

watch(open, (value) => {
  if (value) {
    password.value = generatePassword(policy.value)
    errorMessage.value = ''
  }
})

async function save() {
  if (!props.student) {
    return
  }
  errorMessage.value = ''
  if (password.value.length < 6) {
    errorMessage.value = 'Пароль должен содержать минимум 6 символов'
    return
  }
  loading.value = true
  try {
    await api.update(props.student.id, { password: password.value })
    toast.add({ title: `Пароль «${props.student.username}» обновлён`, color: 'success' })
    emit('saved', [{ username: props.student.username, password: password.value }])
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сбросить пароль')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Сброс пароля"
    :description="student ? `Новый пароль для «${student.username}».` : undefined"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <form
        class="space-y-5"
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
          label="Новый пароль"
          name="password"
          required
        >
          <div class="flex items-center gap-2">
            <UInput
              v-model="password"
              class="flex-1 font-mono"
              icon="i-lucide-key-round"
            />
            <UButton
              label="Сгенерировать"
              icon="i-lucide-refresh-cw"
              color="neutral"
              variant="subtle"
              @click="password = generatePassword(policy)"
            />
          </div>
        </UFormField>

        <PasswordPolicyFields v-model="policy" />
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
          label="Сохранить пароль"
          icon="i-lucide-check"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
