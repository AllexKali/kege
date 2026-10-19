<script setup lang="ts">
import type { PasswordPolicy, RoleName } from '~/types/api'

/** Создание пользователя (ученика, учителя или администратора) — зона супер-админа. */
const open = defineModel<boolean>('open', { default: false })

const emit = defineEmits<{ created: [{ username: string, password: string | null }[]] }>()

const api = useUsersApi()

const username = ref('')
const role = ref<RoleName>('teacher')
const mode = ref<'generate' | 'manual'>('generate')
const password = ref('')
const confirm = ref('')
const subjects = ref<string[]>(['informatics'])
const policy = ref<PasswordPolicy>({ length: 10, digits: true, lowercase: true, uppercase: true, symbols: false })

const loading = ref(false)
const errorMessage = ref('')

const roleItems: { label: string, value: RoleName, description: string }[] = [
  { label: 'Учитель', value: 'teacher', description: 'Ведёт группы, выдаёт задания, видит аналитику' },
  { label: 'Админ', value: 'admin', description: 'Полный доступ, включая управление пользователями' },
  { label: 'Ученик', value: 'student', description: 'Проходит назначенные варианты' }
]

const modeItems = [
  { label: 'Сгенерировать', value: 'generate' },
  { label: 'Задать вручную', value: 'manual' }
]

watch(open, (value) => {
  if (value) {
    username.value = ''
    role.value = 'teacher'
    mode.value = 'generate'
    password.value = ''
    confirm.value = ''
    subjects.value = ['informatics']
    errorMessage.value = ''
  }
})

async function save() {
  errorMessage.value = ''
  const login = username.value.trim()
  if (login.length < 3) {
    errorMessage.value = 'Логин должен содержать минимум 3 символа'
    return
  }
  if (mode.value === 'manual') {
    if (password.value.length < 6) {
      errorMessage.value = 'Пароль должен содержать минимум 6 символов'
      return
    }
    if (password.value !== confirm.value) {
      errorMessage.value = 'Пароли не совпадают'
      return
    }
  }

  loading.value = true
  try {
    const created = await api.create({
      username: login,
      role: role.value,
      generate_password: mode.value === 'generate',
      password: mode.value === 'manual' ? password.value : undefined,
      password_policy: mode.value === 'generate' ? { ...policy.value } : undefined,
      subjects: role.value === 'teacher' ? subjects.value : undefined
    })
    emit('created', [{ username: created.username, password: created.password }])
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось создать пользователя')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Новый пользователь"
    description="Пароль можно задать вручную или сгенерировать по критериям."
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
          label="Логин"
          name="username"
          required
        >
          <UInput
            v-model="username"
            placeholder="ivan_petrov"
            icon="i-lucide-user"
            autofocus
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Роль"
          name="role"
          required
        >
          <USelect
            v-model="role"
            :items="roleItems"
            icon="i-lucide-shield"
            class="w-full"
          />
        </UFormField>

        <UFormField
          v-if="role === 'teacher'"
          label="Предметы"
          name="subjects"
        >
          <SubjectPicker v-model="subjects" />
        </UFormField>

        <div>
          <p class="text-sm font-medium text-highlighted mb-2">
            Пароль
          </p>
          <URadioGroup
            v-model="mode"
            :items="modeItems"
            orientation="horizontal"
          />
        </div>

        <PasswordPolicyFields
          v-if="mode === 'generate'"
          v-model="policy"
        />

        <template v-else>
          <UFormField
            label="Пароль"
            name="password"
            required
          >
            <UInput
              v-model="password"
              type="password"
              icon="i-lucide-key-round"
              autocomplete="new-password"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Повторите пароль"
            name="confirm"
            required
          >
            <UInput
              v-model="confirm"
              type="password"
              icon="i-lucide-lock"
              autocomplete="new-password"
              class="w-full"
            />
          </UFormField>
        </template>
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
          label="Создать пользователя"
          icon="i-lucide-user-plus"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
