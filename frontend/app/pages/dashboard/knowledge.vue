<script setup lang="ts">
import type { FipiImportResponse, KnowledgeTask, Subject, SubjectProfile, VariantResponse } from '~/types/api'

/**
 * База знаний заданий (ТЗ, раздел 8): задания по предмету без привязки к варианту.
 *
 * Задание можно создать здесь и позже включить в вариант; задание, созданное
 * внутри варианта, тоже появляется здесь. Связанные задания (например, инф.
 * 19–21, ист. 9–12) группируются по общему условию (stimulus).
 */
definePageMeta({ title: 'База знаний', roles: ['teacher', 'admin'] })

const knowledgeApi = useKnowledgeApi()
const subjectsApi = useSubjectsApi()
const variantsApi = useVariantsApi()
const router = useRouter()
const toast = useToast()
const { user, isAdmin } = useAuth()

const subjects = ref<Subject[]>([])
const subjectFilter = ref('')
const profile = ref<SubjectProfile | null>(null)
const tasks = ref<KnowledgeTask[]>([])

const loading = ref(false)
const errorMessage = ref('')
const search = ref('')
const examFilter = ref<string | number>('all')
const draftFilter = ref('all')
const onlyUnassigned = ref(false)

// --- выделение заданий для сборки варианта
const selectedIds = ref<string[]>([])

// --- удаление
const deleteOpen = ref(false)
const deletingTask = ref<KnowledgeTask | null>(null)
const deleting = ref(false)

// --- создание варианта из выбранных
const variantModalOpen = ref(false)
const newVariantTitle = ref('')
const newVariantKind = ref<'exam' | 'topic'>('exam')
const newVariantYear = ref<number | null>(null)
const newVariantPublic = ref(false)
const creatingVariant = ref(false)

// --- добавление в существующий вариант
const addModalOpen = ref(false)
const variantOptions = ref<VariantResponse[]>([])
const targetVariantId = ref<number | undefined>(undefined)
const loadingVariants = ref(false)
const addingTasks = ref(false)

// --- импорт из банка ФИПИ
// --- Import from FIPI bank
const fipiImportOpen = ref(false)

// --- Import task by number from Kompege
const kompegeImportOpen = ref(false)
const kompegeTaskId = ref<number | null>(null)
const kompegeImportSubject = ref('')
const kompegeImporting = ref(false)

async function importKompegeTask() {
  if (!kompegeTaskId.value || kompegeTaskId.value < 1) {
    toast.add({ title: 'Укажите номер задачи', color: 'warning' })
    return
  }
  kompegeImporting.value = true
  try {
    const res = await knowledgeApi.importKompegeTask({
      task_id: kompegeTaskId.value,
      subject: kompegeImportSubject.value || subjectFilter.value || 'informatics'
    })
    toast.add({ title: 'Задача импортирована', description: `ID: ${res.task_id}`, color: 'success' })
    kompegeImportOpen.value = false
    kompegeTaskId.value = null
    await loadTasks()
  } catch (e: unknown) {
    const msg = (e as { data?: { detail?: string } })?.data?.detail || (e as Error)?.message || 'Ошибка импорта'
    toast.add({ title: msg, color: 'error' })
  } finally {
    kompegeImporting.value = false
  }
}

const subjectOptions = computed(() =>
  subjects.value.map(subject => ({ label: subject.name, value: subject.code }))
)

const examOptions = computed(() => [
  { label: 'Все номера', value: 'all' },
  ...((profile.value?.tasks ?? []).map(item => ({
    label: `№${item.exam_number}`,
    value: item.exam_number
  })))
])

const draftOptions = [
  { label: 'Все задания', value: 'all' },
  { label: 'Черновики', value: 'draft' },
  { label: 'Опубликованные', value: 'published' }
]

const subjectName = computed(
  () => subjects.value.find(item => item.code === subjectFilter.value)?.name ?? subjectFilter.value
)

/** Группы заданий: по общему условию (stimulus) и «без общего условия». */
const groups = computed(() => {
  const map = new Map<string, { key: string, stimulus: KnowledgeTask['stimulus'], tasks: KnowledgeTask[] }>()
  for (const task of tasks.value) {
    const key = task.stimulus_id ?? '__none__'
    if (!map.has(key)) {
      map.set(key, { key, stimulus: task.stimulus, tasks: [] })
    }
    map.get(key)!.tasks.push(task)
  }
  return [...map.values()].sort((a, b) => {
    if (a.key === '__none__') return 1
    if (b.key === '__none__') return -1
    return 0
  })
})

const selectedCount = computed(() => selectedIds.value.length)

function isSelected(taskId: string): boolean {
  return selectedIds.value.includes(taskId)
}

function toggle(taskId: string) {
  selectedIds.value = isSelected(taskId)
    ? selectedIds.value.filter(id => id !== taskId)
    : [...selectedIds.value, taskId]
}

function toggleGroup(group: { tasks: KnowledgeTask[] }) {
  const ids = group.tasks.map(task => task.task_id)
  const allSelected = ids.every(isSelected)
  selectedIds.value = allSelected
    ? selectedIds.value.filter(id => !ids.includes(id))
    : [...new Set([...selectedIds.value, ...ids])]
}

function clearSelection() {
  selectedIds.value = []
}

/**
 * Размеры таблицы ответа для задания (информатика 25–27) или `null`, если ответ
 * вводится строкой. Для учителя табличный ответ тоже показываем таблицей.
 */
function tableKey(task: KnowledgeTask) {
  const type = task.answer_type ?? 'text'
  if (type !== 'text' && type !== 'table') {
    return null
  }
  return answerTableConfig(task.exam_number ?? task.number)
}

// ------------------------------------------------------------- загрузка

async function loadSubjects() {
  try {
    subjects.value = await subjectsApi.list()
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы')
  }
  if (!subjectFilter.value && subjects.value.length) {
    subjectFilter.value = subjects.value[0]?.code ?? ''
  }
}

async function loadProfile() {
  if (!subjectFilter.value) {
    profile.value = null
    return
  }
  try {
    profile.value = await subjectsApi.profile(subjectFilter.value)
  } catch {
    profile.value = null
  }
}

async function loadTasks() {
  if (!subjectFilter.value) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    tasks.value = await knowledgeApi.listTasks({
      subject: subjectFilter.value,
      exam_number: examFilter.value === 'all' ? undefined : Number(examFilter.value),
      is_draft: draftFilter.value === 'draft'
        ? true
        : draftFilter.value === 'published' ? false : undefined,
      search: search.value.trim() || undefined,
      unassigned: onlyUnassigned.value || undefined
    })
    const present = new Set(tasks.value.map(task => task.task_id))
    selectedIds.value = selectedIds.value.filter(id => present.has(id))
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить базу знаний')
  } finally {
    loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | undefined

async function onSubjectChanged() {
  selectedIds.value = []
  examFilter.value = 'all'
  search.value = ''
  await loadProfile()
  await loadTasks()
}

/** После импорта показываем задания того предмета, в который они попали. */
async function onFipiImported(res: FipiImportResponse) {
  if (res.subject && res.subject !== subjectFilter.value) {
    subjectFilter.value = res.subject
    await onSubjectChanged()
    return
  }
  await loadTasks()
}

watch(examFilter, loadTasks)
watch(draftFilter, loadTasks)
watch(onlyUnassigned, loadTasks)
watch(search, () => {
  if (searchTimer) {
    clearTimeout(searchTimer)
  }
  searchTimer = setTimeout(loadTasks, 300)
})

onMounted(async () => {
  await loadSubjects()
  await loadProfile()
  await loadTasks()
})

function canManage(task: KnowledgeTask): boolean {
  return isAdmin.value || (task.author_id !== null && task.author_id === user.value?.id)
}

/** Правка содержимого: как canManage, но задания ФИПИ — общий пул предмета. */
function canEdit(task: KnowledgeTask): boolean {
  return canManage(task) || Boolean(task.external_guid)
}

/** Править группу (общее условие) может только её автор или администратор. */
function canManageStimulus(stimulus: { author_id?: string | null }): boolean {
  return isAdmin.value || (stimulus.author_id != null && stimulus.author_id === user.value?.id)
}

// --------------------------------------------------------- форма задания

function openCreate() {
  router.push({
    path: '/dashboard/task',
    query: { subject: subjectFilter.value, returnTo: '/dashboard/knowledge' }
  })
}

function openFreeCreate() {
  router.push({ path: '/dashboard/task', query: { subject: subjectFilter.value, free: '1', returnTo: '/dashboard/knowledge' } })
}

function openEdit(task: KnowledgeTask) {
  router.push({
    path: '/dashboard/task',
    query: {
      subject: subjectFilter.value,
      task: task.task_id,
      returnTo: '/dashboard/knowledge'
    }
  })
}

// --------------------------------------------------------------- удаление

function askDelete(task: KnowledgeTask) {
  deletingTask.value = task
  deleteOpen.value = true
}

async function confirmDelete() {
  if (!deletingTask.value) {
    return
  }
  deleting.value = true
  try {
    await knowledgeApi.deleteTask(deletingTask.value.task_id)
    toast.add({ title: 'Задание удалено', color: 'success' })
    deleteOpen.value = false
    deletingTask.value = null
    await loadTasks()
  } catch (err) {
    toast.add({
      title: 'Не удалось удалить',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    deleting.value = false
  }
}

// ------------------------------------------------- сборка варианта

function openVariantModal() {
  newVariantTitle.value = ''
  newVariantKind.value = 'exam'
  newVariantYear.value = null
  newVariantPublic.value = false
  variantModalOpen.value = true
}

async function createVariantFromSelected() {
  if (!newVariantTitle.value.trim() || !selectedIds.value.length) {
    return
  }
  creatingVariant.value = true
  try {
    const created = await knowledgeApi.createVariantFromTasks({
      subject: subjectFilter.value,
      title: newVariantTitle.value.trim(),
      kind: newVariantKind.value,
      year: newVariantYear.value,
      is_public: newVariantPublic.value,
      task_ids: selectedIds.value
    })
    toast.add({ title: 'Вариант создан', color: 'success' })
    variantModalOpen.value = false
    clearSelection()
    router.push(`/dashboard/variants/${created.id}`)
  } catch (err) {
    toast.add({
      title: 'Не удалось создать вариант',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    creatingVariant.value = false
  }
}

async function openAddModal() {
  addModalOpen.value = true
  targetVariantId.value = undefined
  loadingVariants.value = true
  try {
    const all = await variantsApi.list(undefined, subjectFilter.value)
    variantOptions.value = all.filter(
      variant => isAdmin.value || variant.author_id === user.value?.id
    )
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить варианты',
      description: apiErrorMessage(err),
      color: 'error'
    })
    variantOptions.value = []
  } finally {
    loadingVariants.value = false
  }
}

async function addToExistingVariant() {
  if (!targetVariantId.value || !selectedIds.value.length) {
    return
  }
  addingTasks.value = true
  try {
    const result = await knowledgeApi.addTasksToVariant(targetVariantId.value, selectedIds.value)
    toast.add({
      title: 'Задания добавлены',
      description: `В варианте теперь ${result.tasks_count} заданий`,
      color: 'success'
    })
    addModalOpen.value = false
    clearSelection()
    await loadTasks()
  } catch (err) {
    toast.add({
      title: 'Не удалось добавить задания',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    addingTasks.value = false
  }
}

const variantSelectOptions = computed(() =>
  variantOptions.value.map(variant => ({
    label: `${variant.title} · ${variant.tasks_count} зад.`,
    value: variant.id
  }))
)

function openGroupEdit(stimulusId: string) {
  router.push({
    path: '/dashboard/knowledge-group',
    query: { subject: subjectFilter.value, stimulus: stimulusId }
  })
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          База знаний заданий
        </h1>
        <p class="text-sm text-muted">
          Задания хранятся по предметам: создавайте их без варианта, а затем собирайте варианты.
        </p>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <UButton
          label="Новое задание"
          icon="i-lucide-plus"
          color="primary"
          :disabled="!subjectFilter"
          @click="openCreate"
        />
        <UButton
          label="Импорт из ФИПИ"
          icon="i-lucide-landmark"
          color="neutral"
          variant="outline"
          @click="fipiImportOpen = true"
        />
        <UButton
          label="Импорт из Kompege"
          icon="i-lucide-download"
          color="neutral"
          variant="outline"
          @click="kompegeImportOpen = true"
        />
        <UButton
          label="Без шаблона предмета"
          icon="i-lucide-file-plus-2"
          color="neutral"
          variant="outline"
          :disabled="!subjectFilter"
          @click="openFreeCreate"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: loadTasks }]"
    />

    <UCard :ui="{ body: 'p-0 sm:p-0' }">
      <template #header>
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div class="flex flex-wrap items-center gap-2">
            <UBadge
              :label="`Всего: ${tasks.length}`"
              color="neutral"
              variant="subtle"
            />
            <UBadge
              v-if="subjectName"
              :label="subjectName"
              color="primary"
              variant="subtle"
            />
          </div>
          <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
            <USelect
              v-model="subjectFilter"
              :items="subjectOptions"
              icon="i-lucide-book-marked"
              aria-label="Предмет"
              class="w-full sm:w-44"
              @update:model-value="onSubjectChanged"
            />
            <USelect
              v-model="examFilter"
              :items="examOptions"
              aria-label="Номер задания"
              class="w-full sm:w-36"
            />
            <USelect
              v-model="draftFilter"
              :items="draftOptions"
              icon="i-lucide-file-pen-line"
              aria-label="Черновики"
              class="w-full sm:w-44"
            />
            <UInput
              v-model="search"
              placeholder="Поиск: текст, ответ, № задания"
              icon="i-lucide-search"
              aria-label="Поиск"
              class="w-full sm:w-64"
            />
          </div>
        </div>
        <div class="mt-3">
          <UCheckbox
            v-model="onlyUnassigned"
            label="Только задания, которых нет ни в одном варианте"
          />
        </div>
      </template>

      <div
        v-if="loading"
        class="flex items-center justify-center py-16"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-7 animate-spin text-muted"
        />
      </div>

      <div
        v-else-if="!errorMessage && !tasks.length"
        class="p-10 text-center"
      >
        <UIcon
          name="i-lucide-book-open"
          class="mx-auto mb-3 size-10 text-muted"
        />
        <p class="font-medium text-highlighted">
          {{ search ? 'Ничего не найдено' : 'В базе знаний пока нет заданий' }}
        </p>
        <p class="mt-1 text-sm text-muted">
          Создайте первое задание — оно появится здесь и его можно будет добавить в вариант.
        </p>
        <div class="mt-4 flex flex-col items-center justify-center gap-2 sm:flex-row">
          <UButton
            label="Новое задание"
            icon="i-lucide-plus"
            color="primary"
            @click="openCreate"
          />
          <UButton
            label="Импорт из ФИПИ"
            icon="i-lucide-landmark"
            color="neutral"
            variant="outline"
            @click="fipiImportOpen = true"
          />
          <UButton
            label="Импорт из Kompege"
            icon="i-lucide-download"
            color="neutral"
            variant="outline"
            @click="kompegeImportOpen = true"
          />
          <UButton
            label="Без шаблона предмета"
            icon="i-lucide-file-plus-2"
            color="neutral"
            variant="outline"
            :disabled="!subjectFilter"
            @click="openFreeCreate"
          />
        </div>
      </div>

      <div
        v-else
        class="divide-y divide-default"
      >
        <div
          v-for="group in groups"
          :key="group.key"
          class="p-4"
        >
          <!-- Заголовок группы: общее условие (stimulus) -->
          <div
            v-if="group.stimulus"
            class="mb-3 rounded-lg border border-default bg-elevated/40 p-3"
          >
            <div class="mb-2 flex flex-wrap items-center gap-2">
              <UCheckbox
                :model-value="group.tasks.every(task => isSelected(task.task_id))"
                aria-label="Выбрать все задания условия"
                @update:model-value="toggleGroup(group)"
              />
              <UBadge
                v-if="group.stimulus.kb_number != null"
                :label="`Группа №${group.stimulus.kb_number}`"
                color="primary"
                variant="solid"
              />
              <UBadge
                :label="group.stimulus.numbers ? `№${group.stimulus.numbers} · ${group.tasks.length} зад.` : `Общее условие · ${group.tasks.length} зад.`"
                color="primary"
                variant="subtle"
              />
              <span
                v-if="group.stimulus.title"
                class="text-sm font-medium text-highlighted"
              >{{ group.stimulus.title }}</span>
              <div class="ml-auto">
                <UButton
                  v-if="canManageStimulus(group.stimulus)"
                  size="xs"
                  color="neutral"
                  variant="ghost"
                  icon="i-lucide-pencil"
                  label="Изменить группу"
                  @click="openGroupEdit(group.stimulus.id)"
                />
              </div>
            </div>
            <div
              v-if="group.stimulus.content"
              class="max-h-40 overflow-auto text-sm text-toned"
            >
              <TaskHtml :html="group.stimulus.content" />
            </div>
          </div>

          <div class="space-y-2">
            <div
              v-for="task in group.tasks"
              :key="task.task_id"
              class="flex items-start gap-3 rounded-lg border border-default p-3"
            >
              <UCheckbox
                :model-value="isSelected(task.task_id)"
                class="mt-1"
                aria-label="Выбрать задание"
                @update:model-value="toggle(task.task_id)"
              />

              <div class="min-w-0 flex-1 space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                  <UBadge
                    v-if="task.kb_number != null"
                    :label="`№${task.kb_number}`"
                    color="primary"
                    variant="solid"
                  />
                  <UBadge
                    :label="`№${task.exam_number ?? task.number}`"
                    color="neutral"
                    variant="subtle"
                  />
                  <UBadge
                    :label="task.answer_type"
                    color="neutral"
                    variant="outline"
                  />
                  <UBadge
                    v-if="task.is_free_response"
                    label="без шаблона"
                    color="warning"
                    variant="subtle"
                  />
                  <UBadge
                    v-if="!task.is_published"
                    label="черновик"
                    color="warning"
                    variant="subtle"
                    icon="i-lucide-file-pen-line"
                  />
                  <UBadge
                    v-if="task.files.length"
                    :label="`файлов: ${task.files.length}`"
                    color="neutral"
                    variant="subtle"
                  />
                  <UBadge
                    v-if="task.uses_count"
                    :label="`в ${task.uses_count} вар.`"
                    color="neutral"
                    variant="subtle"
                  />
                  <span
                    v-if="task.author_username"
                    class="text-xs text-muted"
                  >автор: {{ task.author_username }}</span>
                </div>
                <div class="line-clamp-3 text-sm text-toned">
                  <TaskHtml :html="task.text" />
                </div>
                <div
                  v-if="task.key"
                  class="text-xs text-muted"
                >
                  <template v-if="tableKey(task)">
                    <p class="mb-1">
                      Ответ:
                    </p>
                    <AnswerTable
                      :model-value="task.key"
                      :rows="tableKey(task)?.rows ?? 0"
                      :cols="tableKey(task)?.cols ?? 0"
                      readonly
                    />
                  </template>
                  <p
                    v-else
                    class="truncate"
                  >
                    Ответ: <span class="font-mono">{{ task.key }}</span>
                  </p>
                </div>
              </div>

              <div class="flex shrink-0 items-center gap-1">
                <UButton
                  v-if="canEdit(task)"
                  icon="i-lucide-pencil"
                  color="neutral"
                  variant="ghost"
                  size="sm"
                  aria-label="Изменить задание"
                  @click="openEdit(task)"
                />
                <UButton
                  v-if="canManage(task)"
                  icon="i-lucide-trash"
                  color="error"
                  variant="ghost"
                  size="sm"
                  aria-label="Удалить задание"
                  @click="askDelete(task)"
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </UCard>

    <!-- Панель выбранных заданий -->
    <div
      v-if="selectedCount"
      class="sticky bottom-4 z-10 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-default bg-default/95 p-3 shadow-lg backdrop-blur"
    >
      <div class="flex items-center gap-2">
        <UBadge
          :label="`Выбрано: ${selectedCount}`"
          color="primary"
          variant="subtle"
        />
        <UButton
          label="Снять выделение"
          color="neutral"
          variant="ghost"
          size="sm"
          @click="clearSelection"
        />
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <UButton
          label="Добавить в вариант"
          icon="i-lucide-file-plus"
          color="neutral"
          variant="subtle"
          @click="openAddModal"
        />
        <UButton
          label="Создать вариант"
          icon="i-lucide-file-stack"
          color="primary"
          @click="openVariantModal"
        />
      </div>
    </div>

    <!-- Удаление задания -->
    <UModal
      v-model:open="deleteOpen"
      title="Удалить задание?"
    >
      <template #body>
        <p class="text-sm text-toned">
          Задание будет удалено из базы знаний. Если по нему уже отвечали ученики,
          удаление запрещено. Связи с вариантами снимаются автоматически.
        </p>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="deleteOpen = false"
          />
          <UButton
            label="Удалить"
            color="error"
            :loading="deleting"
            @click="confirmDelete"
          />
        </div>
      </template>
    </UModal>

    <!-- Создание варианта из выбранных заданий -->
    <UModal
      v-model:open="variantModalOpen"
      title="Вариант из выбранных заданий"
      :description="`Будет добавлено заданий: ${selectedCount}`"
    >
      <template #body>
        <div class="space-y-4">
          <UFormField
            label="Название"
            name="title"
            required
          >
            <UInput
              v-model="newVariantTitle"
              placeholder="Например, «Подборка №1»"
              class="w-full"
            />
          </UFormField>
          <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <UFormField label="Тип">
              <USelect
                v-model="newVariantKind"
                :items="[{ label: 'Полный вариант', value: 'exam' }, { label: 'Подборка', value: 'topic' }]"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Год">
              <UInput
                v-model.number="newVariantYear"
                type="number"
                min="2000"
                max="2100"
                class="w-full"
              />
            </UFormField>
          </div>
          <UCheckbox
            v-model="newVariantPublic"
            label="Общий вариант (видят все учителя)"
          />
        </div>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="variantModalOpen = false"
          />
          <UButton
            label="Создать"
            color="primary"
            :loading="creatingVariant"
            :disabled="!newVariantTitle.trim()"
            @click="createVariantFromSelected"
          />
        </div>
      </template>
    </UModal>

    <!-- Добавление в существующий вариант -->
    <UModal
      v-model:open="addModalOpen"
      title="Добавить в вариант"
      :description="`Будет добавлено заданий: ${selectedCount}`"
    >
      <template #body>
        <div
          v-if="loadingVariants"
          class="flex items-center justify-center py-8"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <UFormField
          v-else-if="variantOptions.length"
          label="Вариант"
          name="target_variant"
        >
          <USelect
            v-model="targetVariantId"
            :items="variantSelectOptions"
            placeholder="Выберите вариант"
            class="w-full"
          />
        </UFormField>
        <p
          v-else
          class="text-sm text-muted"
        >
          Нет доступных вариантов по предмету. Создайте новый вариант.
        </p>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="addModalOpen = false"
          />
          <UButton
            label="Добавить"
            color="primary"
            :loading="addingTasks"
            :disabled="!targetVariantId"
            @click="addToExistingVariant"
          />
        </div>
      </template>
    </UModal>

    <!-- Import task by number from Kompege -->
    <UModal
      v-model:open="kompegeImportOpen"
      title="Импорт задачи из Kompege"
    >
      <template #body>
        <div class="space-y-4">
          <UFormField
            label="Номер задачи (например, 31498)"
            name="kompege_id"
          >
            <UInput
              v-model.number="kompegeTaskId"
              type="number"
              min="1"
              placeholder="31498"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Предмет"
            name="kompege_subject"
          >
            <USelect
              v-model="kompegeImportSubject"
              :items="subjectOptions"
              placeholder="Предмет"
              class="w-full"
            />
          </UFormField>
          <p class="text-xs text-muted">
            Если предмет не выбран, используется текущий фильтр предмета.
          </p>
        </div>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="kompegeImportOpen = false"
          />
          <UButton
            label="Импортировать"
            color="primary"
            :loading="kompegeImporting"
            :disabled="!kompegeTaskId"
            @click="importKompegeTask"
          />
        </div>
      </template>
    </UModal>

    <!-- Import from FIPI -->
    <KnowledgeFipiImportModal
      v-model:open="fipiImportOpen"
      :default-subject="subjectFilter"
      @imported="onFipiImported"
    />
  </div>
</template>
