<script setup lang="ts">
import type { RoleName, UserResponse } from '~/types/api'

/** Смена роли пользователя (только супер-администратор). */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ user: UserResponse | null }>()
const emit = defineEmits<{ saved: [UserResponse] }>()

const api = useUsersApi()
const toast = useToast()

const role = ref<RoleName>('student')
const loading = ref(false)
const errorMessage = ref('')

const roleItems: { label: string, value: RoleName, description: string }[] = [
  { label: 'Ученик', value: 'student', description: 'Проходит назначенные варианты' },
  { label: 'Учитель', value: 'teacher', description: 'Ведёт группы, выдаёт задания, видит аналитику' },
  { label: 'Администратор', value: 'admin', description: 'Полный доступ, включая управление пользователями' }
]

const currentRole = computed<RoleName>(() => (props.user?.roles[0]?.name as RoleName) ?? 'student')

watch(open, (value) => {
  if (value) {
    role.value = currentRole.value
    errorMessage.value = ''
  }
})

async function save() {
  if (!props.user) {
    return
  }
  errorMessage.value = ''
  if (role.value === currentRole.value) {
    open.value = false
    return
  }
  loading.value = true
  try {
    const updated = await api.update(props.user.id, { role: role.value })
    toast.add({ title: `Роль «${updated.username}» изменена`, color: 'success' })
    emit('saved', updated)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось изменить роль')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Смена роли"
    :description="user ? `Новая роль для «${user.username}».` : undefined"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <div class="space-y-5">
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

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

        <p
          v-if="currentRole === 'admin' && role !== 'admin'"
          class="text-sm text-muted"
        >
          Пользователь потеряет доступ к управлению. Нельзя разжаловать последнего администратора.
        </p>
      </div>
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
          label="Сохранить роль"
          icon="i-lucide-check"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
