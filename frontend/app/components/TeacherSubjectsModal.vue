<script setup lang="ts">
import type { UserResponse } from '~/types/api'

/**
 * Назначение предметов учителю (Этап 1, ТЗ раздел 4.4). Только администратор.
 */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ user: UserResponse | null }>()
const emit = defineEmits<{ saved: [] }>()

const api = useSubjectsApi()
const toast = useToast()

const selected = ref<string[]>([])
const loading = ref(false)
const saving = ref(false)
const errorMessage = ref('')

watch(open, async (value) => {
  if (!value || !props.user) {
    return
  }
  selected.value = []
  errorMessage.value = ''
  loading.value = true
  try {
    const res = await api.teacherSubjects(props.user.id)
    selected.value = res.subjects
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы учителя')
  } finally {
    loading.value = false
  }
})

async function save() {
  if (!props.user) {
    return
  }
  saving.value = true
  errorMessage.value = ''
  try {
    await api.setTeacherSubjects(props.user.id, selected.value)
    toast.add({ title: `Предметы «${props.user.username}» обновлены`, color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить предметы')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Предметы учителя"
    :description="user ? `Набор предметов для «${user.username}».` : undefined"
    :ui="{ content: 'sm:max-w-lg' }"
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
          v-if="loading"
          class="flex items-center gap-2 text-sm text-muted"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-4 animate-spin"
          />
          Загрузка…
        </div>

        <SubjectPicker
          v-else
          v-model="selected"
        />

        <p class="text-xs text-muted">
          Отзыв предмета не удаляет уже созданные варианты, назначения и попытки —
          учитель просто не сможет создавать новое по этому предмету.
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
          label="Сохранить"
          icon="i-lucide-check"
          color="primary"
          :loading="saving"
          :disabled="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
