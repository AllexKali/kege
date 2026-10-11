<script setup lang="ts">
import type { GroupResponse } from '~/types/api'

/** Добавление выбранного ученика в одну из групп учителя. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  student: { id: string, username: string } | null
  groups: GroupResponse[]
}>()
const emit = defineEmits<{ added: [] }>()

const api = useGroupsApi()
const toast = useToast()

const groupId = ref<number | undefined>(undefined)
const loading = ref(false)
const errorMessage = ref('')

watch(open, (value) => {
  if (value) {
    groupId.value = undefined
    errorMessage.value = ''
  }
})

const items = computed(() =>
  props.groups.map(group => ({ label: group.name, value: group.id }))
)

async function save() {
  if (!props.student || groupId.value === undefined) {
    errorMessage.value = 'Выберите группу'
    return
  }
  const studentId = props.student.id
  const group = groupId.value
  loading.value = true
  errorMessage.value = ''
  try {
    const res = await api.addStudent(group, { student_id: studentId })
    toast.add({ title: res.message, color: 'success' })
    emit('added')
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось добавить ученика в группу')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Добавить в группу"
    :description="student ? `Выберите группу для «${student.username}».` : undefined"
    :ui="{ content: 'sm:max-w-md' }"
  >
    <template #body>
      <div class="space-y-4">
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <div
          v-if="!groups.length"
          class="rounded-lg border border-dashed border-default p-4 text-sm text-muted text-center"
        >
          У вас пока нет групп. Создайте группу на странице «Группы».
        </div>

        <UFormField
          v-else
          label="Группа"
          name="group"
          required
        >
          <USelect
            v-model="groupId"
            :items="items"
            placeholder="Выберите группу"
            icon="i-lucide-users-round"
            class="w-full"
          />
        </UFormField>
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
          label="Добавить"
          icon="i-lucide-user-plus"
          color="primary"
          :loading="loading"
          :disabled="!groups.length || groupId === undefined"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
