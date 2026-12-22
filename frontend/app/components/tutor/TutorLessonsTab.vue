<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type {
  GroupResponse,
  TutorLesson,
  TutorLessonStatus,
  TutorLessonsFilters,
  TutorTargetKind
} from '~/types/api'

import { useTutorBalances, useTutorApi } from '~/composables/useTutorApi'
import TutorConfirmModal from '~/components/tutor/TutorConfirmModal.vue'
import TutorLessonModal from '~/components/tutor/TutorLessonModal.vue'
import { formatDateTime } from '~/utils/datetime'
import {
  TUTOR_LESSON_STATUS_OPTIONS,
  TUTOR_LESSON_TYPE_OPTIONS,
  tutorBalanceLabel,
  tutorStatusColor,
  tutorTargetFromKey,
  tutorTargetKey,
  tutorTargetLabel
} from '~/utils/tutor'

const props = defineProps<{
  filters: TutorLessonsFilters
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  initialStudentId?: string
  initialGroupId?: number | null
  autoCreate?: boolean
}>()

const emit = defineEmits<{
  'update:filters': [value: TutorLessonsFilters]
  'changed': []
  'create': []
}>()

const api = useTutorApi()
const balances = useTutorBalances()
const toast = useToast()

const items = ref<TutorLesson[]>([])
const loading = ref(false)
const errorMessage = ref('')
const modalOpen = ref(false)
const editing = ref<TutorLesson | null>(null)
const deleteOpen = ref(false)
const lessonToDelete = ref<TutorLesson | null>(null)
const deleteScopeOpen = ref(false)
const deleteScope = ref<'series' | 'occurrence'>('occurrence')
const deleting = ref(false)

const columns: TableColumn<TutorLesson>[] = [
  { accessorKey: 'starts_at', header: 'Дата и время' },
  { id: 'target', header: 'Ученик / группа' },
  { id: 'lesson_type', header: 'Тип' },
  { id: 'status', header: 'Статус' },
  { accessorKey: 'topic', header: 'Тема' },
  { id: 'balance', header: 'Остаток' },
  { accessorKey: 'comment', header: 'Комментарий' },
  { id: 'actions', header: '' }
]

const goalOptions = computed(() => [
  { label: 'Все цели', value: 'all' },
  ...props.students.map(student => ({ label: student.username, value: `student:${student.id}` })),
  ...props.groups.map(group => ({ label: `Группа: ${group.name}`, value: `group:${group.id}` }))
])
const statusOptions = computed(() => [
  { label: 'Все статусы', value: 'all' },
  ...TUTOR_LESSON_STATUS_OPTIONS
])
const typeOptions = computed(() => [
  { label: 'Все типы', value: 'all' },
  ...TUTOR_LESSON_TYPE_OPTIONS
])
const hasFilters = computed(() => Boolean(
  props.filters.dateFrom || props.filters.dateTo || props.filters.studentId
  || props.filters.groupId != null || props.filters.status || props.filters.lessonType
))

function patch(value: Partial<TutorLessonsFilters>) {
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
  set: (value: string) => patch({ status: (value === 'all' ? '' : value) as TutorLessonStatus | '' })
})
const typeModel = computed({
  get: () => props.filters.lessonType || 'all',
  set: (value: string) => patch({ lessonType: (value === 'all' ? '' : value) as TutorLessonsFilters['lessonType'] })
})

function balanceLabel(item: TutorLesson) {
  const kind: TutorTargetKind = item.group_id != null ? 'group' : 'student'
  return tutorBalanceLabel(balances.get(kind, item.group_id ?? item.student_id))
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await api.lessons(props.filters)
    await balances.loadTargets(
      items.value.map(item => item.student_id).filter((id): id is string => Boolean(id)),
      items.value.map(item => item.group_id).filter((id): id is number => id != null)
    )
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить занятия')
    items.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  modalOpen.value = true
}

function openEdit(item: TutorLesson) {
  editing.value = item
  modalOpen.value = true
}

function requestDelete(item: TutorLesson) {
  lessonToDelete.value = item
  if (item.recurrence_unit) {
    deleteScope.value = 'occurrence'
    deleteScopeOpen.value = true
    return
  }
  deleteOpen.value = true
}

async function confirmDelete(scope?: 'series' | 'occurrence') {
  const item = lessonToDelete.value
  deleteOpen.value = false
  deleteScopeOpen.value = false
  lessonToDelete.value = null
  if (!item?.id) return
  deleting.value = true
  try {
    await api.deleteLesson(item.id, {
      scope: item.recurrence_unit ? (scope ?? deleteScope.value) : undefined,
      occurrence_start: item.occurrence_start ?? undefined
    })
    toast.add({ title: 'Занятие удалено. Остаток пересчитан', color: 'success' })
    if (item.student_id) await balances.refresh('student', item.student_id)
    if (item.group_id != null) await balances.refresh('group', item.group_id)
    emit('changed')
    await load()
  } catch (err) {
    toast.add({ title: 'Не удалось удалить занятие', description: apiErrorMessage(err), color: 'error' })
  } finally {
    deleting.value = false
  }
}

async function onSaved() {
  emit('changed')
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
          Занятия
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
              :items="statusOptions"
              class="w-48"
            />
          </UFormField>
          <UFormField label="Тип">
            <USelect
              v-model="typeModel"
              :items="typeOptions"
              class="w-48"
            />
          </UFormField>
          <UButton
            v-if="hasFilters"
            label="Сбросить фильтры"
            icon="i-lucide-x"
            color="neutral"
            variant="ghost"
            @click="patch({ dateFrom: '', dateTo: '', studentId: '', groupId: null, status: '', lessonType: '' })"
          />
          <UButton
            label="Добавить занятие"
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
        name="i-lucide-calendar-check"
        class="mx-auto size-9 text-dimmed"
      />
      <p class="mt-2 font-medium text-highlighted">
        {{ hasFilters ? 'Нет занятий по выбранным фильтрам' : 'Занятий пока нет' }}
      </p>
      <UButton
        v-if="!hasFilters"
        label="Добавить занятие"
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
      <template #starts_at-cell="{ row }">
        <div class="whitespace-nowrap">
          <p>{{ formatDateTime(row.original.starts_at) }}</p>
          <p
            v-if="row.original.duration_minutes"
            class="text-xs text-muted"
          >
            {{ row.original.duration_minutes }} мин
          </p>
        </div>
      </template>
      <template #target-cell="{ row }">
        {{ tutorTargetLabel(row.original) }}
      </template>
      <template #lesson_type-cell="{ row }">
        {{ TUTOR_LESSON_TYPE_OPTIONS.find(item => item.value === row.original.lesson_type)?.label }}
      </template>
      <template #status-cell="{ row }">
        <UBadge
          :label="TUTOR_LESSON_STATUS_OPTIONS.find(item => item.value === row.original.status)?.label || row.original.status"
          :color="tutorStatusColor(row.original.status)"
          variant="subtle"
        />
      </template>
      <template #balance-cell="{ row }">
        <UBadge
          :label="balanceLabel(row.original).label"
          :color="balanceLabel(row.original).color"
          variant="subtle"
        />
      </template>
      <template #comment-cell="{ row }">
        <span class="text-sm text-muted">{{ row.original.comment || '—' }}</span>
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

  <TutorLessonModal
    v-model:open="modalOpen"
    :lesson="editing"
    :students="props.students"
    :groups="props.groups"
    :initial-student-id="props.initialStudentId"
    :initial-group-id="props.initialGroupId"
    @saved="onSaved"
  />

  <TutorConfirmModal
    v-model:open="deleteOpen"
    title="Удалить занятие?"
    description="Остаток цели будет пересчитан. Отметки посещаемости будут удалены."
    :loading="deleting"
    @confirm="confirmDelete"
  />

  <UModal
    v-model:open="deleteScopeOpen"
    title="Что удалить?"
    description="Занятие повторяется. Можно удалить одно вхождение или всю серию."
    :ui="{ content: 'sm:max-w-md' }"
  >
    <template #body>
      <div class="grid gap-2">
        <UButton
          label="Удалить только это занятие"
          color="error"
          variant="outline"
          :loading="deleting"
          @click="confirmDelete('occurrence')"
        />
        <UButton
          label="Удалить всю серию"
          color="error"
          :loading="deleting"
          @click="confirmDelete('series')"
        />
      </div>
    </template>
  </UModal>
</template>
