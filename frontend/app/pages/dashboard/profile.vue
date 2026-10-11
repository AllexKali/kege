<script setup lang="ts">
definePageMeta({ title: 'Профиль' })

const auth = useAuth()
const { request } = useApi()
const toast = useToast()

const form = reactive({ old_password: '', new_password: '', confirm: '' })
const loading = ref(false)
const errorMessage = ref('')

const roleLabels: Record<string, string> = {
  student: 'Ученик',
  teacher: 'Учитель',
  admin: 'Администратор'
}

const createdAt = computed(() => {
  if (!auth.user.value?.created_at) {
    return '—'
  }
  return new Date(auth.user.value.created_at).toLocaleString('ru-RU')
})

function resetForm() {
  form.old_password = ''
  form.new_password = ''
  form.confirm = ''
}

async function onChangePassword() {
  errorMessage.value = ''
  if (form.new_password.length < 6) {
    errorMessage.value = 'Новый пароль должен содержать минимум 6 символов'
    return
  }
  if (form.new_password !== form.confirm) {
    errorMessage.value = 'Пароли не совпадают'
    return
  }
  loading.value = true
  try {
    await request('/api/v1/auth/change-password', {
      method: 'POST',
      body: {
        old_password: form.old_password,
        new_password: form.new_password
      }
    })
    resetForm()
    toast.add({
      title: 'Пароль изменён',
      description: 'Используйте новый пароль при следующем входе',
      color: 'success'
    })
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось изменить пароль')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <UCard>
      <template #header>
        <h2 class="font-semibold text-highlighted">
          Учётная запись
        </h2>
      </template>

      <dl class="grid gap-4 sm:grid-cols-2">
        <div>
          <dt class="text-sm text-muted">
            Логин
          </dt>
          <dd class="font-medium text-highlighted">
            {{ auth.user.value?.username || '—' }}
          </dd>
        </div>
        <div>
          <dt class="text-sm text-muted">
            Роли
          </dt>
          <dd class="flex flex-wrap gap-1 mt-1">
            <UBadge
              v-for="role in auth.user.value?.roles || []"
              :key="role.id"
              :label="roleLabels[role.name] || role.name"
              color="primary"
              variant="subtle"
            />
          </dd>
        </div>
        <div>
          <dt class="text-sm text-muted">
            Статус
          </dt>
          <dd>
            <UBadge
              :label="auth.user.value?.is_active ? 'Активен' : 'Заблокирован'"
              :color="auth.user.value?.is_active ? 'success' : 'error'"
              variant="subtle"
            />
          </dd>
        </div>
        <div>
          <dt class="text-sm text-muted">
            Дата создания
          </dt>
          <dd class="font-medium text-highlighted">
            {{ createdAt }}
          </dd>
        </div>
      </dl>
    </UCard>

    <UCard>
      <template #header>
        <div>
          <h2 class="font-semibold text-highlighted">
            Смена пароля
          </h2>
          <p class="text-sm text-muted">
            После самостоятельной смены пароля изначальный пароль, сохранённый учителем, стирается.
          </p>
        </div>
      </template>

      <form
        class="space-y-4 max-w-md"
        @submit.prevent="onChangePassword"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <UFormField
          label="Текущий пароль"
          name="old_password"
          required
        >
          <UInput
            v-model="form.old_password"
            type="password"
            autocomplete="current-password"
            icon="i-lucide-key-round"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Новый пароль"
          name="new_password"
          required
        >
          <UInput
            v-model="form.new_password"
            type="password"
            autocomplete="new-password"
            icon="i-lucide-lock"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Повторите новый пароль"
          name="confirm"
          required
        >
          <UInput
            v-model="form.confirm"
            type="password"
            autocomplete="new-password"
            icon="i-lucide-lock"
            class="w-full"
          />
        </UFormField>

        <UButton
          type="submit"
          label="Изменить пароль"
          icon="i-lucide-check"
          color="primary"
          :loading="loading"
        />
      </form>
    </UCard>
  </div>
</template>
