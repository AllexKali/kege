<script setup lang="ts">
import type { TaskPreview, TaskResponse, TaskUpdate } from '~/types/api'

/** Модалка правки задачи: ключ, условие, комментарий, решение, скрытие. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ task: TaskPreview | null }>()
const emit = defineEmits<{ saved: [TaskResponse] }>()

const api = useVariantsApi()

const key = ref('')
const comment = ref('')
const text = ref('')
const solveText = ref('')
const isHidden = ref(false)
const loading = ref(false)
const errorMessage = ref('')

watch(open, (value) => {
  if (value && props.task) {
    key.value = props.task.key
    comment.value = props.task.comment ?? ''
    text.value = props.task.text
    solveText.value = props.task.solve_text ?? ''
    isHidden.value = props.task.is_hidden
    errorMessage.value = ''
  }
})

async function save() {
  if (!props.task) {
    return
  }
  errorMessage.value = ''
  // Пустой ключ бэкенд примет, но проверка ответов по нему всегда будет
  // «неверно» — не даём случайно сломать задание.
  if (!key.value.trim()) {
    errorMessage.value = 'Укажите правильный ответ'
    return
  }
  loading.value = true
  try {
    const body: TaskUpdate = {
      key: key.value,
      comment: comment.value,
      text: text.value,
      solve_text: solveText.value,
      is_hidden: isHidden.value
    }
    const saved = await api.updateTask(props.task.task_id, body)
    emit('saved', saved)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить задачу')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="task ? `Задача ${task.number}` : 'Правка задачи'"
    description="Изменения сразу применятся ко всем назначениям этого варианта."
    :ui="{ content: 'max-w-3xl' }"
  >
    <template #body>
      <form
        class="space-y-4"
        @submit.prevent="save"
      >
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <div class="grid gap-4 sm:grid-cols-2">
          <UFormField
            label="Правильный ответ"
            name="key"
            required
          >
            <UInput
              v-model="key"
              placeholder="Например, 42"
              class="w-full font-mono"
            />
          </UFormField>

          <UFormField
            label="Комментарий / источник"
            name="comment"
          >
            <UInput
              v-model="comment"
              placeholder="Автор, источник"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField
          label="Условие задачи (HTML)"
          name="text"
        >
          <UTextarea
            v-model="text"
            :rows="8"
            class="w-full font-mono"
          />
        </UFormField>

        <UFormField
          label="Авторское решение"
          name="solve_text"
        >
          <UTextarea
            v-model="solveText"
            :rows="6"
            class="w-full font-mono"
          />
        </UFormField>

        <USwitch
          v-model="isHidden"
          label="Скрыть задачу от учеников"
        />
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
          label="Сохранить"
          icon="i-lucide-check"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
