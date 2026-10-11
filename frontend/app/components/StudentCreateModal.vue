<script setup lang="ts">
import type { GroupResponse, PasswordPolicy } from '~/types/api'

/** Создание одного ученика с паролём вручную или по критериям. */
const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{ groups?: GroupResponse[] }>(), {
  groups: () => []
})
const emit = defineEmits<{ created: [{ username: string, password: string | null }[]] }>()

const api = useUsersApi()
const groupsApi = useGroupsApi()
const toast = useToast()

const username = ref('')
const mode = ref<'generate' | 'manual'>('generate')
const password = ref('')
const confirm = ref('')
const groupId = ref<number | undefined>(undefined)
const policy = ref<PasswordPolicy>({ length: 10, digits: true, lowercase: true, uppercase: true, symbols: false })

const loading = ref(false)
const errorMessage = ref('')

const modeItems = [
  { label: 'Сгенерировать', value: 'generate' },
  { label: 'Задать вручную', value: 'manual' }
]

const groupItems = computed(() =>
  props.groups.map(group => ({ label: group.name, value: group.id }))
)

watch(open, (value) => {
  if (value) {
    username.value = ''
    mode.value = 'generate'
    password.value = ''
    confirm.value = ''
    groupId.value = undefined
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
      role: 'student',
      generate_password: mode.value === 'generate',
      password: mode.value === 'manual' ? password.value : undefined,
      password_policy: mode.value === 'generate' ? { ...policy.value } : undefined
    })
    if (groupId.value !== undefined) {
      try {
        await groupsApi.addStudent(groupId.value, { student_id: created.id })
      } catch (err) {
        toast.add({
          title: 'Ученик создан, но не добавлен в группу',
          description: apiErrorMessage(err),
          color: 'warning'
        })
      }
    }
    toast.add({ title: `Ученик «${created.username}» создан`, color: 'success' })
    emit('created', [{ username: created.username, password: created.password }])
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось создать ученика')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Новый ученик"
    description="Ученик войдёт в систему с этим логином и паролем."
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

        <UFormField
          v-if="groups.length"
          label="Сразу добавить в группу"
          name="group"
          hint="необязательно"
        >
          <USelect
            v-model="groupId"
            :items="groupItems"
            placeholder="Не добавлять в группу"
            icon="i-lucide-users-round"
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
          label="Создать ученика"
          icon="i-lucide-user-plus"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
