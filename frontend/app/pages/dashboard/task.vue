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
const isFreeResponse = computed(() => route.query.free === '1' || isFreeResponseTask(task.value))

function isFreeResponseTask(value: TaskPreview | KnowledgeTask | null): boolean {
  return !!value && 'is_free_response' in value && value.is_free_response
}

/** Предзаполнение при быстром создании из состава группы. */
const initialExamNumber = computed(() => {
  const value = Number(route.query.exam_number)
  return Number.isFinite(value) && value >= 1 ? value : null
})
const initialStimulusId = computed(() => {
  const value = route.query.stimulus
  return typeof value === 'string' && value ? value : null
})
/** Оставшиеся номера группы (после сохранения откроется следующий). */
const pendingNumbers = computed(() => {
  const value = route.query.pending
  return typeof value === 'string' ? value : ''
})

/** Куда вернуться после сохранения/отмены (по умолчанию — база знаний). */
const returnTo = computed(() => {
  const value = route.query.returnTo
  return typeof value === 'string' && value.startsWith('/') ? value : '/dashboard/knowledge'
})

/**
 * Целевой маршрут возврата. Для группы номеров к пути добавляется её `stimulus`,
 * чтобы вернуться именно в редактируемую группу, а не в список.
 */
const returnLocation = computed(() => {
  const [path, queryString] = returnTo.value.split('?')
  const query: Record<string, string> = {}
  if (queryString) {
    for (const [key, value] of new URLSearchParams(queryString)) query[key] = value
  }
  if (initialStimulusId.value && !query.stimulus) {
    query.stimulus = initialStimulusId.value
  }
  if (subject.value && !query.subject) query.subject = subject.value
  return { path: path || '/dashboard/knowledge', query } as const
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
  router.push(returnLocation.value)
}

function onSaved() {
  // Быстрое создание номеров: открываем следующий из очереди, пока она не опустеет.
  if (pendingNumbers.value) {
    const [next, ...rest] = pendingNumbers.value.split(',').filter(Boolean)
    if (!next) {
      goBack()
      return
    }
    const query: Record<string, string> = {
      subject: subject.value,
      returnTo: returnTo.value,
      stimulus: initialStimulusId.value ?? '',
      exam_number: next
    }
    if (rest.length) query.pending = rest.join(',')
    router.replace({ path: '/dashboard/task', query })
    return
  }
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
      :key="`${editingTaskId ?? 'new'}:${initialExamNumber ?? ''}:${initialStimulusId ?? ''}`"
      :variant-id="variantId"
      :subject="subject"
      :profile="profile"
      :task="task"
      :initial-exam-number="initialExamNumber"
      :initial-stimulus-id="initialStimulusId"
      :free-response="isFreeResponse"
      @saved="onSaved"
      @cancel="onCancel"
    />
  </div>
</template>
