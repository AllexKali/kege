<script setup lang="ts">
import type { KnowledgeTask, SubjectProfile, TaskPreview } from '~/types/api'
import { apiErrorMessage } from '~/composables/useApi'

/**
 * Страница задания конструктора (ТЗ, раздел 8): создание и правка задания
 * без модального окна. Открывается из базы знаний и из конструктора варианта;
 * возвращает туда, откуда пришли.
 *
 * Маршрут: `/dashboard/task?subject=informatics[&variant=<id>][&task=<uuid>][&returnTo=<path>]`.
 * `variant` — задание создаётся сразу в варианте; `task` — режим правки.
 */
definePageMeta({ title: 'Задание', roles: ['teacher', 'admin'] })

const route = useRoute()
const router = useRouter()
const knowledgeApi = useKnowledgeApi()
const subjectsApi = useSubjectsApi()

const subject = computed(() => String(route.query.subject ?? ''))
const variantId = computed(() => {
  const value = Number(route.query.variant)
  return Number.isFinite(value) && value > 0 ? value : null
})
const editingTaskId = computed(() => {
  const value = route.query.task
  return typeof value === 'string' && value ? value : null
})
const isEdit = computed(() => editingTaskId.value !== null)

/** Куда вернуться после сохранения/отмены (по умолчанию — база знаний). */
const returnTo = computed(() => {
  const value = route.query.returnTo
  return typeof value === 'string' && value.startsWith('/') ? value : '/dashboard/knowledge'
})

const profile = ref<SubjectProfile | null>(null)
const task = ref<TaskPreview | KnowledgeTask | null>(null)
const loading = ref(true)
const errorMessage = ref('')

async function loadProfile() {
  if (!subject.value) {
    profile.value = null
    return
  }
  try {
    profile.value = await subjectsApi.profile(subject.value)
  } catch {
    profile.value = null
  }
}

async function loadTask() {
  if (!editingTaskId.value) {
    task.value = null
    return
  }
  try {
    task.value = await knowledgeApi.getTask(editingTaskId.value)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить задание')
    task.value = null
  }
}

onMounted(async () => {
  loading.value = true
  errorMessage.value = ''
  if (!subject.value) {
    errorMessage.value = 'Не указан предмет задания'
    loading.value = false
    return
  }
  try {
    await Promise.all([loadProfile(), loadTask()])
  } finally {
    loading.value = false
  }
})

function goBack() {
  router.push(returnTo.value)
}

function onSaved() {
  goBack()
}

function onCancel() {
  goBack()
}
</script>

<template>
  <div class="space-y-4">
    <div>
      <UButton
        label="Назад"
        icon="i-lucide-arrow-left"
        color="neutral"
        variant="link"
        size="xs"
        class="-ml-2"
        @click="goBack"
      />
      <h1 class="text-xl font-semibold text-highlighted">
        {{ isEdit ? 'Задание' : 'Новое задание' }}
      </h1>
      <p
        v-if="profile"
        class="text-sm text-muted"
      >
        Предмет: {{ profile.name }}<span v-if="variantId"> · задание добавляется в вариант</span>
      </p>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
    />

    <div
      v-if="loading"
      class="py-10 text-center text-sm text-muted"
    >
      Загрузка…
    </div>

    <TaskForm
      v-else-if="subject && !errorMessage"
      :variant-id="variantId"
      :subject="subject"
      :profile="profile"
      :task="task"
      @saved="onSaved"
      @cancel="onCancel"
    />
  </div>
</template>
