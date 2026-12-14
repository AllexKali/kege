<script setup lang="ts">
import type {
  StimulusResponse,
  SubjectProfile,
  SubmissionConfig,
  SubmissionConfigInput,
  TaskPreview,
  VariantDetailResponse
} from '~/types/api'

definePageMeta({ title: 'Вариант (КИМ)', roles: ['teacher', 'admin'] })

const route = useRoute()
const router = useRouter()
const api = useVariantsApi()
const constructorApi = useConstructorApi()
const subjectsApi = useSubjectsApi()
const { downloadFile } = useApi()
const toast = useToast()
const { user, isAdmin } = useAuth()

const variantId = Number(route.params.id)

const variant = ref<VariantDetailResponse | null>(null)
const profile = ref<SubjectProfile | null>(null)
const subjects = ref<{ code: string, name: string }[]>([])
const stimuliById = ref<Record<string, StimulusResponse>>({})
const loading = ref(false)
const errorMessage = ref('')

const expanded = ref<Record<string, boolean>>({})
const search = ref('')
const visibilitySaving = ref(false)
const downloadingFiles = ref(false)
const publishing = ref(false)

// Конструктор: удаление, перестановка, экспорт, предпросмотр.
const knowledgePickerOpen = ref(false)
const removeOpen = ref(false)
const removeTarget = ref<TaskPreview | null>(null)
const removing = ref(false)
const duplicatingTask = ref<string | null>(null)
const reordering = ref(false)
const exporting = ref(false)
const previewOpen = ref(false)
const previewAnswers = ref<Record<string, string>>({})

// Настройки дополнительных каналов сдачи по умолчанию (docs/student-submissions.md).
const submissionOpen = ref(false)
const submissionSaving = ref(false)
const submissionEnabled = ref(false)
const submissionCommentEnabled = ref(false)
const submissionCommentPrompt = ref('Комментарий или вопрос преподавателю')
const submissionFilesEnabled = ref(false)
const submissionFilesMaxCount = ref(5)
const submissionCodeEnabled = ref(false)
const submissionCodeLanguage = ref('python')
const submissionReviewPolicy = ref<'auto' | 'advisory' | 'manual'>('auto')

/** Есть ли в варианте вложенные файлы (тогда доступно скачивание архивом). */
const hasFiles = computed(
  () => (variant.value?.tasks ?? []).some(task => (task.files?.length ?? 0) > 0)
)

/** Может ли текущий пользователь менять вариант (автор или администратор). */
const canManage = computed(
  () => !!variant.value
    && (isAdmin.value || (!!user.value && variant.value.author_id === user.value.id))
)

/** Правит задание автор, администратор или любой учитель предмета для заданий ФИПИ. */
function canManageTask(task: TaskPreview): boolean {
  if (isAdmin.value) {
    return true
  }
  if (task.author_id != null && task.author_id === user.value?.id) {
    return true
  }
  // Задания открытого банка ФИПИ — общий курируемый пул предмета: ключи может
  // заполнить любой учитель с доступом (проверяет backend).
  return Boolean(task.external_guid)
}

/** Сколько заданий ещё без ответа (черновики). */
const draftCount = computed(
  () => (variant.value?.tasks ?? []).filter(task => !task.is_published).length
)

async function load() {
  if (!Number.isFinite(variantId)) {
    errorMessage.value = 'Некорректный номер варианта'
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    variant.value = await api.get(variantId)
    fillSubmissionConfig(variant.value.submission_config)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить вариант')
    variant.value = null
    return
  } finally {
    loading.value = false
  }
  await Promise.all([loadProfile(), loadStimuli(), loadSubjects()])
}

/** Структура экзамена предмета для формы конструктора (backend, не дублируется). */
async function loadProfile() {
  const subject = variant.value?.subject
  if (!subject) {
    profile.value = null
    return
  }
  try {
    profile.value = await subjectsApi.profile(subject)
  } catch {
    profile.value = null
  }
}

/** Общие условия предмета — для предпросмотра и связки с заданиями. */
async function loadStimuli() {
  const subject = variant.value?.subject
  if (!subject) {
    stimuliById.value = {}
    return
  }
  try {
    const list = await constructorApi.listStimuli(subject)
    stimuliById.value = Object.fromEntries(list.map(item => [item.id, item]))
  } catch {
    stimuliById.value = {}
  }
}

/** Справочник предметов для названий (не критичен для страницы). */
async function loadSubjects() {
  try {
    subjects.value = await subjectsApi.list()
  } catch {
    subjects.value = []
  }
}

onMounted(load)

function toggle(taskId: string) {
  expanded.value[taskId] = !expanded.value[taskId]
}

/** Короткое представление ключа для строки-заголовка задания. */
function keyPreview(key: string): string {
  return formatAnswerLines(key).replace(/\n/g, ' · ') || '—'
}

/** Показывать ли ключ задания таблицей (задания 25, 26, 27). */
function hasTableKey(task: TaskPreview): boolean {
  return answerTableConfig(task.number) !== null
}

function stimulusOf(task: TaskPreview): StimulusResponse | null {
  return (task.stimulus_id && stimuliById.value[task.stimulus_id]) || null
}

/** Общее условие над заданием: скрыто, если дублирует текст (импорт 19). */
function visibleStimulus(task: TaskPreview): StimulusResponse | null {
  const stimulus = stimulusOf(task)
  return shouldShowStimulus(stimulus, task.text) ? stimulus : null
}

function openCreate() {
  router.push({
    path: '/dashboard/task',
    query: {
      subject: variant.value?.subject ?? '',
      variant: variantId,
      returnTo: `/dashboard/variants/${variantId}`
    }
  })
}

function openEdit(task: TaskPreview) {
  router.push({
    path: '/dashboard/task',
    query: {
      subject: variant.value?.subject ?? '',
      variant: variantId,
      task: task.task_id,
      returnTo: `/dashboard/variants/${variantId}`
    }
  })
}

/** Открывает выбор заданий из базы знаний (ТЗ, раздел 8). */
function openKnowledgePicker() {
  knowledgePickerOpen.value = true
}

/** Перестановка заданий: отправляем новый порядок в backend и обновляем список. */
async function move(task: TaskPreview, delta: number) {
  const current = variant.value
  if (!current) {
    return
  }
  const tasks = [...current.tasks]
  const index = tasks.findIndex(item => item.task_id === task.task_id)
  const target = index + delta
  if (index < 0 || target < 0 || target >= tasks.length) {
    return
  }
  reordering.value = true
  const swapped = tasks[index]!
  tasks[index] = tasks[target]!
  tasks[target] = swapped
  try {
    await constructorApi.reorder(current.id, tasks.map(item => item.task_id))
    variant.value = { ...current, tasks }
  } catch (err) {
    toast.add({
      title: 'Не удалось изменить порядок',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    reordering.value = false
  }
}

function askRemove(task: TaskPreview) {
  removeTarget.value = task
  removeOpen.value = true
}

async function confirmRemove() {
  const current = variant.value
  const target = removeTarget.value
  if (!current || !target) {
    return
  }
  removing.value = true
  try {
    await constructorApi.removeTask(current.id, target.task_id)
    const tasks = current.tasks.filter(item => item.task_id !== target.task_id)
    variant.value = { ...current, tasks, tasks_count: tasks.length }
    removeOpen.value = false
    toast.add({ title: 'Задание убрано из варианта', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось убрать задание',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    removing.value = false
  }
}

/** Выгрузка варианта в формате `kege-variant/1` (ТЗ, раздел 8). */
async function exportJson() {
  const current = variant.value
  if (!current) {
    return
  }
  exporting.value = true
  try {
    const doc = await constructorApi.exportVariant(current.id)
    const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `${current.title || `variant-${current.id}`}.json`
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (err) {
    toast.add({
      title: 'Не удалось выгрузить вариант',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    exporting.value = false
  }
}

async function toggleVisibility() {
  const current = variant.value
  if (!current) {
    return
  }
  const next = !current.is_public
  visibilitySaving.value = true
  try {
    await api.setVisibility(current.id, next)
    variant.value = { ...current, is_public: next }
    toast.add({
      title: next ? 'Вариант теперь общий' : 'Вариант теперь личный',
      description: next ? 'Его видят все учителя.' : 'Его видите только вы.',
      color: 'success'
    })
  } catch (err) {
    toast.add({
      title: 'Не удалось изменить доступ',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    visibilitySaving.value = false
  }
}

/** Заполняет настройки сдачи из сохранённого конфига варианта. */
function fillSubmissionConfig(config: SubmissionConfigInput | null | undefined): void {
  const comment = config?.comment
  const files = config?.files
  const code = config?.code
  submissionEnabled.value = Boolean(comment?.enabled || files?.enabled || code?.enabled)
  submissionCommentEnabled.value = Boolean(comment?.enabled)
  submissionCommentPrompt.value = comment?.prompt || 'Комментарий или вопрос преподавателю'
  submissionFilesEnabled.value = Boolean(files?.enabled)
  submissionFilesMaxCount.value = files?.max_count ?? 5
  submissionCodeEnabled.value = Boolean(code?.enabled)
  submissionCodeLanguage.value = code?.language || 'python'
  submissionReviewPolicy.value = config?.review_policy ?? 'auto'
}

/** Конфиг для backend; null означает «настройки не заданы». */
function buildSubmissionConfig(): SubmissionConfig | null {
  if (!submissionEnabled.value) {
    return null
  }
  return {
    review_policy: submissionReviewPolicy.value,
    comment: {
      enabled: submissionCommentEnabled.value,
      required: false,
      max_length: 2000,
      prompt: submissionCommentEnabled.value ? submissionCommentPrompt.value : ''
    },
    files: {
      enabled: submissionFilesEnabled.value,
      required: false,
      max_count: submissionFilesMaxCount.value,
      max_bytes: 20 * 1024 * 1024,
      allowed_types: [],
      allowed_extensions: []
    },
    code: {
      enabled: submissionCodeEnabled.value,
      required: false,
      language: submissionCodeLanguage.value,
      starter_code: '',
      max_bytes: 131072,
      mode: 'manual'
    }
  }
}

/** Сохраняет настройки сдачи на уровне варианта. */
async function saveSubmissionConfig(): Promise<void> {
  const current = variant.value
  if (!current) {
    return
  }
  submissionSaving.value = true
  try {
    const updated = await api.setSubmissionConfig(current.id, buildSubmissionConfig())
    variant.value = { ...current, submission_config: updated.submission_config ?? null }
    fillSubmissionConfig(variant.value.submission_config)
    toast.add({
      title: 'Настройки сдачи сохранены',
      description: 'Задания без собственных настроек будут их наследовать.',
      color: 'success'
    })
  } catch (err) {
    toast.add({
      title: 'Не удалось сохранить настройки',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    submissionSaving.value = false
  }
}

/** Публикует вариант: все задания должны быть с ответами. */
async function publishVariant() {
  const current = variant.value
  if (!current) {
    return
  }
  publishing.value = true
  try {
    await api.publish(current.id)
    variant.value = {
      ...current,
      is_published: true,
      tasks: current.tasks.map(task => ({ ...task, is_published: true }))
    }
    toast.add({
      title: 'Вариант опубликован',
      description: 'Теперь его можно назначать ученикам.',
      color: 'success'
    })
  } catch (err) {
    toast.add({
      title: 'Не удалось опубликовать вариант',
      description: apiErrorMessage(err, 'Заполните ответы у всех заданий'),
      color: 'error'
    })
  } finally {
    publishing.value = false
  }
}

/** Имя ZIP-архива по названию варианта (без запрещённых в ФС символов). */
function archiveFilename(): string {
  const safe = (variant.value?.title ?? `variant-${variantId}`)
    .replace(/[\\/:*?"<>|]+/g, '_')
    .trim()
  return `${safe || 'variant-files'}.zip`
}

/** Скачать все файлы варианта одним архивом (backend тянет их с kompege). */
async function downloadAllFiles(): Promise<void> {
  downloadingFiles.value = true
  try {
    await downloadFile(`/api/v1/files/variant/${variantId}/archive`, archiveFilename())
  } catch (err) {
    toast.add({
      title: 'Не удалось скачать файлы',
      description: apiErrorMessage(err, 'Архив недоступен'),
      color: 'error'
    })
  } finally {
    downloadingFiles.value = false
  }
}

const filteredTasks = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term || !variant.value) {
    return variant.value?.tasks ?? []
  }
  return variant.value.tasks.filter((task) => {
    const text = htmlToPlainText(task.text).toLowerCase()
    const key = (task.key ?? '').toLowerCase()
    return text.includes(term) || key.includes(term)
  })
})

async function onTaskSaved() {
  await load()
}

/** Продублировать задание в варианте (копия появляется в конце). */
async function duplicateTask(task: TaskPreview) {
  const current = variant.value
  if (!current) {
    return
  }
  duplicatingTask.value = task.task_id
  try {
    await constructorApi.duplicateTask(current.id, task.task_id)
    await load()
    toast.add({ title: 'Задание продублировано', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось продублировать задание',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    duplicatingTask.value = null
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div class="flex items-center gap-3">
        <UButton
          to="/dashboard/variants"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          aria-label="Назад к списку вариантов"
        />
        <div class="min-w-0">
          <h1 class="text-xl font-semibold text-highlighted truncate">
            {{ variant ? variant.title : 'Вариант' }}
          </h1>
          <p class="text-sm text-muted">
            Предпросмотр, конструктор и правка заданий.
          </p>
        </div>
      </div>
      <UInput
        v-if="variant"
        v-model="search"
        placeholder="Поиск по тексту задания или ключу"
        icon="i-lucide-search"
        class="w-full sm:w-64"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
    />

    <div
      v-if="loading"
      class="flex items-center justify-center py-16"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
    </div>

    <template v-else-if="variant">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <UBadge
            v-if="variant.external_kim"
            :label="`КИМ ${variant.external_kim}`"
            color="primary"
            variant="subtle"
            icon="i-lucide-hash"
          />
          <!-- Вариант без КИМ создан автоматически: показываем его номер (id). -->
          <UBadge
            v-else
            :label="`Вариант №${variant.id}`"
            color="primary"
            variant="subtle"
            icon="i-lucide-hash"
          />
          <UBadge
            v-if="variant.external_kim"
            :label="`№${variant.id}`"
            color="neutral"
            variant="subtle"
            icon="i-lucide-hash"
          />
          <UBadge
            v-if="variant.subject"
            :label="subjects.find(item => item.code === variant?.subject)?.name ?? variant?.subject ?? ''"
            color="neutral"
            variant="subtle"
            icon="i-lucide-book-marked"
          />
          <UBadge
            :label="`${variant.tasks_count} ${plural(variant.tasks_count, 'задание', 'задания', 'заданий')}`"
            color="neutral"
            variant="subtle"
            icon="i-lucide-list-checks"
          />
          <UBadge
            :label="variant.is_public ? 'Общий доступ' : 'Личный'"
            :color="variant.is_public ? 'success' : 'neutral'"
            variant="subtle"
            :icon="variant.is_public ? 'i-lucide-globe' : 'i-lucide-lock'"
          />
          <UBadge
            v-if="!variant.is_published"
            label="Черновик"
            color="warning"
            variant="subtle"
            icon="i-lucide-file-pen-line"
          />
          <span
            v-if="variant.author_username"
            class="text-sm text-muted"
          >
            Автор: {{ variant.author_username }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <UButton
            v-if="hasFiles"
            label="Скачать все файлы"
            icon="i-lucide-download"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="downloadingFiles"
            @click="downloadAllFiles"
          />
          <UButton
            v-if="canManage && !variant.is_published"
            label="Опубликовать вариант"
            icon="i-lucide-send"
            color="warning"
            variant="subtle"
            size="sm"
            :loading="publishing"
            :disabled="draftCount > 0"
            @click="publishVariant"
          />
          <UButton
            v-if="canManage"
            :label="variant.is_public ? 'Сделать личным' : 'Сделать общим'"
            :icon="variant.is_public ? 'i-lucide-lock' : 'i-lucide-globe'"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="visibilitySaving"
            @click="toggleVisibility"
          />
        </div>
      </div>

      <div
        class="flex flex-wrap items-center gap-2"
      >
        <UButton
          v-if="canManage"
          label="Добавить задание"
          icon="i-lucide-plus"
          color="primary"
          size="sm"
          @click="openCreate"
        />
        <UButton
          v-if="canManage && variant.subject"
          label="Из базы знаний"
          icon="i-lucide-book-open"
          color="neutral"
          variant="subtle"
          size="sm"
          @click="openKnowledgePicker"
        />
        <UButton
          v-if="variant.tasks.length"
          label="Предпросмотр ученика"
          icon="i-lucide-eye"
          color="neutral"
          variant="subtle"
          size="sm"
          @click="previewOpen = true"
        />
        <UButton
          v-if="canManage"
          label="Экспорт JSON"
          icon="i-lucide-file-json"
          color="neutral"
          variant="subtle"
          size="sm"
          :loading="exporting"
          @click="exportJson"
        />
        <UBadge
          v-if="canManage && profile"
          :label="`${profile.name} · ${profile.tasks.length}`"
          color="neutral"
          variant="soft"
          size="sm"
        />
      </div>

      <!-- Настройки сдачи по умолчанию: задания без своего конфига их наследуют. -->
      <div
        v-if="canManage"
        class="rounded-xl border border-default bg-default"
      >
        <button
          type="button"
          class="w-full flex flex-wrap items-center gap-3 px-4 py-3 text-left"
          @click="submissionOpen = !submissionOpen"
        >
          <UIcon
            name="i-lucide-paperclip"
            class="size-4 text-muted"
          />
          <span class="flex-1 min-w-0 text-sm font-medium text-highlighted">
            Каналы сдачи по умолчанию
          </span>
          <UBadge
            :label="submissionEnabled ? 'настроены' : 'не настроены'"
            :color="submissionEnabled ? 'primary' : 'neutral'"
            variant="subtle"
            size="sm"
          />
          <UIcon
            :name="submissionOpen ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
            class="size-4 text-muted shrink-0"
          />
        </button>

        <div
          v-if="submissionOpen"
          class="border-t border-default px-4 py-4 space-y-4"
        >
          <p class="text-xs text-muted">
            Ученик сможет приложить фото решения, файл или код, а также оставить комментарий.
            Настройки действуют на все задания варианта; задание может переопределить их.
          </p>

          <UCheckbox
            v-model="submissionEnabled"
            label="Включить дополнительные каналы для заданий варианта"
          />

          <template v-if="submissionEnabled">
            <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <UCheckbox
                v-model="submissionCommentEnabled"
                label="Комментарий или вопрос ученика"
              />
              <UCheckbox
                v-model="submissionFilesEnabled"
                label="Фото и файлы решения"
              />
            </div>

            <div
              v-if="submissionCommentEnabled"
              class="space-y-2"
            >
              <UFormField label="Подпись поля комментария">
                <UInput
                  v-model="submissionCommentPrompt"
                  class="w-full"
                  maxlength="255"
                  placeholder="Комментарий или вопрос преподавателю"
                />
              </UFormField>
            </div>

            <div
              v-if="submissionFilesEnabled"
              class="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              <UFormField label="Максимум файлов">
                <UInput
                  v-model.number="submissionFilesMaxCount"
                  type="number"
                  min="1"
                  max="20"
                  class="w-full"
                />
              </UFormField>
            </div>

            <UCheckbox
              v-model="submissionCodeEnabled"
              label="Код решения (сохраняется и проверяется преподавателем)"
            />

            <div
              v-if="submissionCodeEnabled"
              class="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              <UFormField label="Язык по умолчанию">
                <UInput
                  v-model="submissionCodeLanguage"
                  class="w-full"
                  maxlength="32"
                  placeholder="python"
                />
              </UFormField>
            </div>

            <UFormField
              label="Проверка ответа"
              description="Часть 1 проверяется автоматически, Часть 2 — всегда вручную. Файлы, код и комментарий в Части 1 не влияют на балл."
            >
              <USelect
                v-model="submissionReviewPolicy"
                :items="[
                  { label: 'Автоматически', value: 'auto' },
                  { label: 'Автоматически + посмотреть', value: 'advisory' },
                  { label: 'Только вручную', value: 'manual' }
                ]"
                class="w-full"
              />
            </UFormField>
          </template>

          <div class="flex justify-end">
            <UButton
              label="Сохранить настройки"
              icon="i-lucide-save"
              :loading="submissionSaving"
              @click="saveSubmissionConfig"
            />
          </div>
        </div>
      </div>

      <div class="space-y-3">
        <div
          v-for="task in filteredTasks"
          :key="task.task_id"
          class="rounded-xl border border-default bg-default"
        >
          <button
            type="button"
            class="w-full flex items-center gap-3 px-4 py-3 text-left"
            @click="toggle(task.task_id)"
          >
            <UBadge
              :label="`№${task.order}`"
              color="primary"
              variant="solid"
              size="sm"
            />
            <UBadge
              :label="`ЕГЭ №${task.exam_number ?? task.number}`"
              color="neutral"
              variant="subtle"
              size="sm"
            />
            <span class="flex-1 min-w-0 truncate text-sm text-toned">
              {{ htmlToPlainText(task.text) || 'Без условия' }}
            </span>
            <UBadge
              v-if="task.answer_type && task.answer_type !== 'text'"
              :label="task.answer_type"
              color="neutral"
              variant="subtle"
              size="sm"
            />
            <UBadge
              v-if="task.is_hidden"
              label="скрыта"
              color="warning"
              variant="subtle"
              size="sm"
              icon="i-lucide-eye-off"
            />
            <UBadge
              v-if="!task.is_published"
              label="черновик"
              color="warning"
              variant="subtle"
              size="sm"
              icon="i-lucide-file-pen-line"
            />
            <span class="font-mono text-sm text-highlighted shrink-0 max-w-40 truncate">{{ keyPreview(task.key) }}</span>
            <UIcon
              :name="expanded[task.task_id] ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
              class="size-4 text-muted shrink-0"
            />
          </button>

          <div
            v-if="expanded[task.task_id]"
            class="border-t border-default px-4 py-4 space-y-4"
          >
            <div
              v-if="visibleStimulus(task)"
              class="rounded-lg bg-elevated/60 px-3 py-2 text-sm text-toned"
            >
              <p class="text-xs font-medium text-muted uppercase tracking-wide mb-1">
                {{ visibleStimulus(task)?.numbers ? `Группа номеров №${visibleStimulus(task)?.numbers}` : 'Общее условие' }}
              </p>
              <TaskHtml :html="visibleStimulus(task)?.content" />
            </div>

            <!-- Содержимое приходит с kompege.ru: очищается и рендерит формулы -->
            <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_p]:my-1 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1">
              <TaskHtml :html="task.text" />
            </div>

            <div class="space-y-2">
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Ответ (ключ)
              </p>
              <AnswerTable
                v-if="hasTableKey(task)"
                :model-value="task.key"
                :rows="answerTableConfig(task.number)?.rows ?? 0"
                :cols="answerTableConfig(task.number)?.cols ?? 0"
                readonly
              />
              <span
                v-else
                class="font-mono whitespace-pre-line text-sm text-highlighted"
              >{{ formatAnswerLines(task.key) || '—' }}</span>
            </div>

            <div
              v-if="task.files.length"
              class="space-y-2"
            >
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Файлы
              </p>
              <div class="flex flex-wrap gap-2">
                <a
                  v-for="file in task.files"
                  :key="file.id"
                  :href="fileDownloadUrl(file.id)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-toned hover:bg-elevated/60 transition-colors"
                >
                  <UIcon
                    :name="isImageFile(file.name) ? 'i-lucide-image' : 'i-lucide-file'"
                    class="size-4 text-muted"
                  />
                  <span class="max-w-56 truncate">{{ file.name }}</span>
                  <UBadge
                    :label="fileExtension(file.name) || 'file'"
                    color="neutral"
                    variant="subtle"
                    size="sm"
                  />
                </a>
              </div>
              <img
                v-for="file in task.files.filter(f => isImageFile(f.name))"
                :key="`preview-${file.id}`"
                :src="fileDownloadUrl(file.id)"
                :alt="file.name"
                class="max-h-72 rounded-lg border border-default"
                loading="lazy"
              >
            </div>

            <div
              v-if="task.solve_text"
              class="space-y-1"
            >
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Решение
              </p>
              <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_p]:my-1 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2">
                <TaskHtml :html="task.solve_text" />
              </div>
            </div>

            <div
              v-if="task.comment"
              class="text-xs text-muted"
            >
              Источник: {{ task.comment }}
            </div>

            <div
              v-if="canManage"
              class="flex flex-wrap items-center justify-between gap-2"
            >
              <div class="flex items-center gap-1">
                <UButton
                  icon="i-lucide-arrow-up"
                  color="neutral"
                  variant="ghost"
                  size="sm"
                  aria-label="Переместить выше"
                  :disabled="reordering || filteredTasks.indexOf(task) === 0"
                  @click="move(task, -1)"
                />
                <UButton
                  icon="i-lucide-arrow-down"
                  color="neutral"
                  variant="ghost"
                  size="sm"
                  aria-label="Переместить ниже"
                  :disabled="reordering || filteredTasks.indexOf(task) === filteredTasks.length - 1"
                  @click="move(task, 1)"
                />
                <UButton
                  icon="i-lucide-copy"
                  color="neutral"
                  variant="ghost"
                  size="sm"
                  aria-label="Дублировать задание"
                  :loading="duplicatingTask === task.task_id"
                  @click="duplicateTask(task)"
                />
                <UButton
                  icon="i-lucide-trash"
                  color="error"
                  variant="ghost"
                  size="sm"
                  aria-label="Убрать задание из варианта"
                  @click="askRemove(task)"
                />
              </div>
              <UButton
                v-if="canManageTask(task)"
                label="Редактировать задание"
                icon="i-lucide-pencil"
                color="neutral"
                variant="subtle"
                size="sm"
                @click="openEdit(task)"
              />
            </div>
          </div>
        </div>

        <div
          v-if="!variant.tasks.length"
          class="rounded-xl border border-dashed border-default p-10 text-center text-sm text-muted"
        >
          В этом варианте нет заданий.
        </div>
        <div
          v-else-if="!filteredTasks.length"
          class="rounded-xl border border-dashed border-default p-10 text-center text-sm text-muted"
        >
          По запросу ничего не найдено.
        </div>
      </div>
    </template>

    <KnowledgeTaskPickerModal
      v-if="variant && variant.subject"
      v-model:open="knowledgePickerOpen"
      :variant-id="variantId"
      :subject="variant.subject ?? ''"
      @added="onTaskSaved"
    />

    <!-- Предпросмотр глазами ученика: виджеты ответов, без сохранения. -->
    <UModal
      v-model:open="previewOpen"
      title="Предпросмотр варианта"
      description="Как вариант видит ученик. Ответы никуда не сохраняются."
      :ui="{ content: 'sm:max-w-3xl' }"
    >
      <template #body>
        <div class="space-y-6">
          <div
            v-for="task in variant?.tasks ?? []"
            :key="task.task_id"
            class="space-y-3 rounded-lg border border-default p-4"
          >
            <div class="flex items-center gap-2">
              <UBadge
                :label="`№${task.order}`"
                color="primary"
                variant="solid"
                size="sm"
              />
              <UBadge
                :label="`ЕГЭ №${task.exam_number ?? task.number}`"
                color="neutral"
                variant="subtle"
                size="sm"
              />
              <UBadge
                v-if="task.max_score"
                :label="`${task.max_score} б.`"
                color="neutral"
                variant="subtle"
                size="sm"
              />
              <UBadge
                v-if="task.answer_type && task.answer_type !== 'text'"
                :label="task.answer_type"
                color="neutral"
                variant="subtle"
                size="sm"
              />
            </div>

            <div
              v-if="visibleStimulus(task)"
              class="rounded-lg bg-elevated/60 px-3 py-2 text-sm text-toned"
            >
              <TaskHtml :html="visibleStimulus(task)?.content" />
            </div>

            <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_p]:my-1 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1">
              <TaskHtml :html="task.text" />
            </div>

            <AnswerWidget
              :model-value="previewAnswers[task.task_id] ?? ''"
              :answer-type="task.answer_type"
              :spec="task.answer_spec"
              @update:model-value="previewAnswers[task.task_id] = $event"
            />
          </div>

          <p
            v-if="!variant?.tasks?.length"
            class="text-sm text-muted"
          >
            В варианте пока нет заданий.
          </p>
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="removeOpen"
      title="Убрать задание из варианта"
    >
      <template #body>
        <p class="text-sm text-toned">
          Задание «{{ removeTarget ? (htmlToPlainText(removeTarget.text) || keyPreview(removeTarget.key)) : '' }}»
          будет убрано из этого варианта. Само задание останется в базе — его можно
          добавить в другой вариант.
        </p>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="removeOpen = false"
          />
          <UButton
            label="Убрать"
            icon="i-lucide-trash"
            color="error"
            :loading="removing"
            @click="confirmRemove"
          />
        </div>
      </template>
    </UModal>
  </div>
</template>
