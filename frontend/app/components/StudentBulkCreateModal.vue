<script setup lang="ts">
import type { GroupResponse, PasswordPolicy } from '~/types/api'

/** Массовое создание учеников списком логинов. */
const open = defineModel<boolean>('open', { default: false })

const props = withDefaults(defineProps<{
  groups?: GroupResponse[]
  /** Группа, выбранная по умолчанию (при создании из карточки группы). */
  defaultGroupId?: number
}>(), {
  groups: () => [],
  defaultGroupId: undefined
})
const emit = defineEmits<{ created: [{ username: string, password: string | null }[]] }>()

const api = useUsersApi()
const groupsApi = useGroupsApi()
const toast = useToast()

const rawList = ref('')
const mode = ref<'generate' | 'manual'>('generate')
const password = ref('')
const groupId = ref<number | undefined>(undefined)
const policy = ref<PasswordPolicy>({ length: 10, digits: true, lowercase: true, uppercase: true, symbols: false })

const loading = ref(false)
const errorMessage = ref('')

const modeItems = [
  { label: 'Сгенерировать каждому', value: 'generate' },
  { label: 'Один пароль для всех', value: 'manual' }
]

const groupItems = computed(() =>
  props.groups.map(group => ({ label: group.name, value: group.id }))
)

/** Разбирает textarea: одна строка — один логин, без пустых и повторов. */
const usernames = computed(() => {
  const seen = new Set<string>()
  return rawList.value
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter((line) => {
      if (!line || seen.has(line)) {
        return false
      }
      seen.add(line)
      return true
    })
})

watch(open, (value) => {
  if (value) {
    rawList.value = ''
    mode.value = 'generate'
    password.value = ''
    groupId.value = props.defaultGroupId
    errorMessage.value = ''
  }
})

async function save() {
  errorMessage.value = ''
  if (!usernames.value.length) {
    errorMessage.value = 'Введите хотя бы один логин (по одному в строке)'
    return
  }
  const invalid = usernames.value.filter(name => name.length < 3)
  if (invalid.length) {
    errorMessage.value = `Слишком короткие логины (минимум 3 символа): ${invalid.join(', ')}`
    return
  }
  if (mode.value === 'manual' && password.value.length < 6) {
    errorMessage.value = 'Пароль должен содержать минимум 6 символов'
    return
  }

  loading.value = true
  try {
    const res = await api.bulkCreate({
      students: usernames.value.map(name => ({
        username: name,
        password: mode.value === 'manual' ? password.value : undefined
      })),
      role: 'student',
      generate_password: mode.value === 'generate',
      password_policy: mode.value === 'generate' ? { ...policy.value } : undefined
    })

    if (groupId.value !== undefined) {
      const targetGroup = groupId.value
      const results = await Promise.allSettled(
        res.items.map(item => groupsApi.addStudent(targetGroup, { student_id: item.id }))
      )
      const failed = results.filter(r => r.status === 'rejected').length
      if (failed) {
        toast.add({
          title: `Учеников создано: ${res.created_count}, в группу добавлено не всех`,
          description: `Не удалось добавить: ${failed}`,
          color: 'warning'
        })
      }
    }

    toast.add({ title: `Создано учеников: ${res.created_count}`, color: 'success' })
    emit('created', res.items.map(item => ({ username: item.username, password: item.password })))
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось создать учеников')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Массовое создание учеников"
    description="Введите логины — по одному в строке."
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
          label="Логины учеников"
          name="usernames"
          required
          :hint="`Распознано: ${usernames.length}`"
        >
          <UTextarea
            v-model="rawList"
            :rows="8"
            placeholder="ivan_petrov&#10;maria_sidorova&#10;alex_ivanov"
            class="w-full font-mono"
            autoresize
          />
        </UFormField>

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

        <div>
          <p class="text-sm font-medium text-highlighted mb-2">
            Пароли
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

        <UFormField
          v-else
          label="Пароль для всех"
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
          :label="usernames.length ? `Создать (${usernames.length})` : 'Создать'"
          icon="i-lucide-users"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
