<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type {
  GroupResponse,
  TutorHomework,
  TutorHomeworkFilters,
  TutorHomeworkStatus,
  TutorLesson
} from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import TutorConfirmModal from '~/components/tutor/TutorConfirmModal.vue'
import TutorHomeworkModal from '~/components/tutor/TutorHomeworkModal.vue'
import { formatDateTime } from '~/utils/datetime'
import { richTextToText } from '~/utils/richText'
import {
  TUTOR_HOMEWORK_STATUS_OPTIONS,
  tutorTargetFromKey,
  tutorTargetKey,
  tutorTargetLabel
} from '~/utils/tutor'

const props = defineProps<{
  filters: TutorHomeworkFilters
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  lessons: TutorLesson[]
  initialStudentId?: string
  initialGroupId?: number | null
  autoCreate?: boolean
}>()

const emit = defineEmits<{
  'update:filters': [value: TutorHomeworkFilters]
  'create': []
}>()

const api = useTutorApi()
const toast = useToast()

const items = ref<TutorHomework[]>([])
const loading = ref(false)
const errorMessage = ref('')
const modalOpen = ref(false)
const editing = ref<TutorHomework | null>(null)
const deleteOpen = ref(false)
const homeworkToDelete = ref<TutorHomework | null>(null)
const deleting = ref(false)
const statusSaving = ref<string | null>(null)

const columns: TableColumn<TutorHomework>[] = [
  { accessorKey: 'text', header: 'Задание' },
  { id: 'target', header: 'Ученик / группа' },
  { id: 'lesson', header: 'Занятие' },
  { accessorKey: 'due_at', header: 'Дедлайн' },
  { id: 'status', header: 'Статус' },
  { accessorKey: 'comment', header: 'Комментарий' },
  { id: 'actions', header: '' }
]

function commentPreview(value?: string | null): string {
  const text = richTextToText(value ?? '').trim()
  if (!text) return '—'
  return text.length > 80 ? `${text.slice(0, 80)}…` : text
}

const goalOptions = computed(() => [
  { label: 'Все цели', value: 'all' },
  ...props.students.map(student => ({ label: student.username, value: `student:${student.id}` })),
  ...props.groups.map(group => ({ label: `Группа: ${group.name}`, value: `group:${group.id}` }))
])
const statusFilterOptions = computed(() => [
  { label: 'Все статусы', value: 'all' },
  ...TUTOR_HOMEWORK_STATUS_OPTIONS
])
const hasFilters = computed(() => Boolean(
  props.filters.dateFrom || props.filters.dateTo || props.filters.studentId
  || props.filters.groupId != null || props.filters.status
))

function patch(value: Partial<TutorHomeworkFilters>) {
  emit('update:filters', { ...props.filters, ...value })
}

const dateFromModel = computed({
  get: () => props.filters.dateFrom,
  set: value => patch({ dateFrom: value })
})
const dateToModel = computed({
  get: () => props.filters.dateTo,
  set: value => patch({ dateTo: value })
})
const goalModel = computed({
  get: () => tutorTargetKey({ student_id: props.filters.studentId, group_id: props.filters.groupId }) || 'all',
  set: (value: string) => {
    const target = tutorTargetFromKey(value)
    patch({ studentId: target.studentId, groupId: target.groupId })
  }
})
const statusModel = computed({
  get: () => props.filters.status || 'all',
  set: (value: string) => patch({ status: (value === 'all' ? '' : value) as TutorHomeworkStatus | '' })
})

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await api.homework(props.filters)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить домашние задания')
    items.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  modalOpen.value = true
}

function openEdit(item: TutorHomework) {
  editing.value = item
  modalOpen.value = true
}

function requestDelete(item: TutorHomework) {
  homeworkToDelete.value = item
  deleteOpen.value = true
}

async function confirmDelete() {
  const item = homeworkToDelete.value
  deleteOpen.value = false
  homeworkToDelete.value = null
  if (!item?.id) return
  deleting.value = true
  try {
    await api.deleteHomework(item.id)
    toast.add({ title: 'ДЗ удалено', color: 'success' })
    await load()
  } catch (err) {
    toast.add({ title: 'Не удалось удалить ДЗ', description: apiErrorMessage(err), color: 'error' })
  } finally {
    deleting.value = false
  }
}

/** Статус ДЗ меняется вручную: отдельный select в строке без открытия формы. */
async function setStatus(item: TutorHomework, value: TutorHomeworkStatus) {
  if (value === item.status) return
  statusSaving.value = item.id
  const previous = item.status
  item.status = value
  try {
    await api.updateHomework(item.id, { status: value })
    toast.add({ title: 'Статус ДЗ обновлён', color: 'success' })
  } catch (err) {
    item.status = previous
    toast.add({ title: 'Не удалось изменить статус', description: apiErrorMessage(err), color: 'error' })
  } finally {
    statusSaving.value = null
  }
}

async function onSaved() {
  await load()
}

watch(() => props.filters, () => {
  void load()
}, { deep: true })
watch(() => props.autoCreate, (value) => {
  if (value) openCreate()
})
onMounted(async () => {
  await load()
  if (props.autoCreate) openCreate()
})
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex flex-wrap items-end justify-between gap-3">
        <h2 class="text-lg font-semibold text-highlighted">
          Домашние задания
        </h2>
        <div class="flex flex-wrap items-end gap-2">
          <UFormField label="С">
            <UInput
              v-model="dateFromModel"
              type="date"
              class="w-36"
            />
          </UFormField>
          <UFormField label="По">
            <UInput
              v-model="dateToModel"
              type="date"
              class="w-36"
            />
          </UFormField>
          <UFormField label="Цель">
            <USelectMenu
              v-model="goalModel"
              :items="goalOptions"
              value-key="value"
              class="w-48"
            />
          </UFormField>
          <UFormField label="Статус">
            <USelect
              v-model="statusModel"
              :items="statusFilterOptions"
              class="w-40"
            />
          </UFormField>
          <UButton
            v-if="hasFilters"
            label="Сбросить фильтры"
            icon="i-lucide-x"
            color="neutral"
            variant="ghost"
            @click="patch({ dateFrom: '', dateTo: '', studentId: '', groupId: null, status: '' })"
          />
          <UButton
            label="Добавить ДЗ"
            icon="i-lucide-plus"
            color="primary"
            @click="openCreate"
          />
        </div>
      </div>
    </template>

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
      class="flex items-center justify-center py-12"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
    </div>
    <div
      v-else-if="!errorMessage && !items.length"
      class="py-10 text-center"
    >
      <UIcon
        name="i-lucide-book-open-check"
        class="mx-auto size-9 text-dimmed"
      />
      <p class="mt-2 font-medium text-highlighted">
        {{ hasFilters ? 'Нет ДЗ по выбранным фильтрам' : 'ДЗ пока нет' }}
      </p>
      <UButton
        v-if="!hasFilters"
        label="Добавить ДЗ"
        icon="i-lucide-plus"
        color="primary"
        class="mt-3"
        @click="openCreate"
      />
    </div>
    <UTable
      v-else-if="!errorMessage"
      :data="items"
      :columns="columns"
    >
      <template #text-cell="{ row }">
        <div class="max-w-sm whitespace-normal">
          <p class="whitespace-normal">
            {{ row.original.text }}
          </p>
          <p
            v-if="row.original.assignment_title"
            class="mt-1 text-xs text-muted"
          >
            Назначение: {{ row.original.assignment_title }}
          </p>
          <p
            v-if="row.original.attachments?.length"
            class="mt-1 text-xs text-muted"
          >
            Вложений: {{ row.original.attachments.length }}
          </p>
        </div>
      </template>
      <template #target-cell="{ row }">
        {{ tutorTargetLabel(row.original) }}
      </template>
      <template #lesson-cell="{ row }">
        <span v-if="row.original.lesson_id">
          {{ row.original.lesson_title || `Занятие №${row.original.lesson_id}` }}
        </span>
        <span
          v-else
          class="text-muted"
        >—</span>
      </template>
      <template #due_at-cell="{ row }">
        {{ row.original.due_at ? formatDateTime(row.original.due_at) : '—' }}
      </template>
      <template #status-cell="{ row }">
        <USelect
          :model-value="row.original.status"
          :items="TUTOR_HOMEWORK_STATUS_OPTIONS"
          :loading="statusSaving === row.original.id"
          :aria-label="`Статус ДЗ: ${row.original.text}`"
          class="w-36"
          @update:model-value="value => setStatus(row.original, value as TutorHomeworkStatus)"
        />
      </template>
      <template #comment-cell="{ row }">
        <span
          class="block max-w-xs truncate text-sm text-muted"
          :title="richTextToText(row.original.comment ?? '').trim()"
        >{{ commentPreview(row.original.comment) }}</span>
      </template>
      <template #actions-cell="{ row }">
        <div class="flex justify-end gap-1">
          <UButton
            label="Изменить"
            icon="i-lucide-pencil"
            color="neutral"
            variant="ghost"
            size="xs"
            @click="openEdit(row.original)"
          />
          <UButton
            label="Удалить"
            icon="i-lucide-trash-2"
            color="error"
            variant="ghost"
            size="xs"
            @click="requestDelete(row.original)"
          />
        </div>
      </template>
    </UTable>
  </UCard>

  <TutorHomeworkModal
    v-model:open="modalOpen"
    :homework="editing"
    :students="props.students"
    :groups="props.groups"
    :lessons="props.lessons"
    :initial-student-id="props.initialStudentId"
    :initial-group-id="props.initialGroupId"
    @saved="onSaved"
  />

  <TutorConfirmModal
    v-model:open="deleteOpen"
    title="Удалить ДЗ?"
    description="Задание исчезнет из кабинета. Связь с платформой не изменится."
    :loading="deleting"
    @confirm="confirmDelete"
  />
</template>
