<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { AssignmentMode, AssignmentResponse, AttemptSummary, GroupResponse } from '~/types/api'
import { parseUtc } from '~/utils/datetime'

definePageMeta({ title: 'Назначения' })

const auth = useAuth()
function assignmentDisplayTitle(item: AssignmentResponse): string {
  const base = item.variant_title ?? `Вариант #${item.test_template_id}`
  if (auth.isTeacher.value) {
    return base
  }
  const source = item.start_time ?? item.created_at
  const date = parseUtc(source)
  const suffix = date
    ? `${String(date.getDate()).padStart(2, '0')}.${String(date.getMonth() + 1).padStart(2, '0')}.${date.getFullYear()}`
    : ''
  return suffix ? `${base}_${suffix}` : base
}
const api = useAssignmentsApi()
const attemptsApi = useAttemptsApi()
const groupsApi = useGroupsApi()
const router = useRouter()
const toast = useToast()

const items = ref<AssignmentResponse[]>([])
const attempts = ref<AttemptSummary[]>([])
const groups = ref<GroupResponse[]>([])
const loading = ref(false)
const errorMessage = ref('')

const formOpen = ref(false)
const confirmOpen = ref(false)
const deleting = ref(false)
const editing = ref<AssignmentResponse | null>(null)
const selected = ref<AssignmentResponse | null>(null)

const search = ref('')
// Фильтры учителя по цели назначения и режиму.
const groupFilter = ref('all')
const modeFilter = ref('all')
// Статус — дополнительный фильтр. По умолчанию показываем все актуальные
// задания: назначенные и уже начатые; завершённые остаются отдельным фильтром.
type StudentTab = 'active' | 'assigned' | 'in_progress' | 'finished' | 'all'
const studentTab = ref<StudentTab>('active')
const studentSortDescending = ref(true)
// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'variant', desc: false }])

function sortIcon(direction: false | 'asc' | 'desc'): string {
  if (direction === 'asc') return 'i-lucide-arrow-up'
  if (direction === 'desc') return 'i-lucide-arrow-down'
  return 'i-lucide-arrow-up-down'
}

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return items.value
  }
  return items.value.filter((item) => {
    const variant = assignmentDisplayTitle(item).toLowerCase()
    const target = (item.group_name ?? item.student_username ?? '').toLowerCase()
    return variant.includes(term) || target.includes(term)
  })
})

const columns: TableColumn<AssignmentResponse>[] = [
  {
    id: 'variant',
    header: 'Вариант',
    enableSorting: true,
    accessorFn: row => assignmentDisplayTitle(row)
  },
  { id: 'mode', header: 'Режим', enableSorting: true, accessorFn: row => modeLabel(row.mode) },
  { id: 'target', header: 'Кому', enableSorting: true, accessorFn: row => targetLabel(row) },
  {
    id: 'created_at',
    header: 'Дата назначения',
    enableSorting: true,
    accessorFn: row => parseUtc(row.created_at)?.getTime() ?? 0
  },
  {
    id: 'window',
    header: 'Доступен с / время окончания',
    enableSorting: true,
    accessorFn: row => `${parseUtc(row.start_time)?.toISOString() ?? ''}|${parseUtc(row.deadline)?.toISOString() ?? ''}`
  },
  {
    id: 'attempts',
    header: 'Попытки',
    enableSorting: true,
    accessorFn: row => row.max_attempts ?? Number.MAX_SAFE_INTEGER
  },
  { id: 'answers', header: 'Ответы', enableSorting: true, accessorFn: row => (row.show_answers ? 1 : 0) },
  { id: 'actions', header: '' }
]

// Учитель: фильтрация по группе и режиму поверх поиска.
const groupItems = computed(() => [
  { label: 'Все группы', value: 'all' },
  ...groups.value.map(group => ({ label: group.name, value: String(group.id) }))
])

const modeItems = [
  { label: 'Все режимы', value: 'all' },
  { label: 'Тренажёр', value: 'trainer' },
  { label: 'Проверочная', value: 'exam' },
  { label: 'Станция КЕГЭ', value: 'simulation' }
]

const teacherFiltered = computed(() => filtered.value.filter((item) => {
  if (groupFilter.value !== 'all' && String(item.group_id ?? '') !== groupFilter.value) {
    return false
  }
  if (modeFilter.value !== 'all' && item.mode !== modeFilter.value) {
    return false
  }
  return true
}))

// Завершённые попытки и истёкший дедлайн относятся к законченным; остальные
// делятся на назначенные (без попыток) и те, что уже в процессе.
function studentBucket(assignment: AssignmentResponse): Exclude<StudentTab, 'all' | 'active'> {
  const assignmentAttempts = attempts.value.filter(item => item.assignment_id === assignment.id)
  const hasFinished = assignmentAttempts.some(item => item.is_finished)
  const hasUnfinished = assignmentAttempts.some(item => !item.is_finished)
  const deadline = parseUtc(assignment.deadline)?.getTime()
  const deadlinePassed = deadline != null && now.value > deadline
  if (hasFinished) {
    return 'finished'
  }
  if (deadlinePassed) {
    // Актуализируем время раз в минуту, чтобы статусы «Ещё не открыто»/«Срок истёк»
    // считались без перезагрузки.
    if (assignment.mode === 'trainer' && hasUnfinished) {
      return 'in_progress'
    }
    return 'finished'
  }
  return assignmentAttempts.length > 0 ? 'in_progress' : 'assigned'
}

const studentCounts = computed(() => {
  const counts = { assigned: 0, in_progress: 0, finished: 0, all: filtered.value.length }
  for (const assignment of filtered.value) {
    counts[studentBucket(assignment)] += 1
  }
  return counts
})

const studentTabs = computed(() => [
  { label: 'Актуальные', value: 'active', badge: studentCounts.value.assigned + studentCounts.value.in_progress },
  { label: 'Назначены', value: 'assigned', badge: studentCounts.value.assigned },
  { label: 'В процессе', value: 'in_progress', badge: studentCounts.value.in_progress },
  { label: 'Законченные', value: 'finished', badge: studentCounts.value.finished },
  { label: 'Все', value: 'all', badge: studentCounts.value.all }
])

const studentVisible = computed(() => {
  if (studentTab.value === 'active') {
    return filtered.value.filter(assignment => studentBucket(assignment) !== 'finished')
  }
  if (studentTab.value === 'all') {
    return filtered.value
  }
  return filtered.value.filter(assignment => studentBucket(assignment) === studentTab.value)
})

// Сначала новые назначения, затем старые.
const studentSorted = computed(() => [...studentVisible.value].sort((a, b) => {
  const aCreated = parseUtc(a.created_at)?.getTime() ?? 0
  const bCreated = parseUtc(b.created_at)?.getTime() ?? 0
  if (aCreated !== bCreated) {
    return studentSortDescending.value ? bCreated - aCreated : aCreated - bCreated
  }
  const byAvailable = Number(statusOf(b).canStart) - Number(statusOf(a).canStart)
  if (byAvailable !== 0) return byAvailable
  return a.id - b.id
}))

async function load(silent = false) {
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    items.value = await api.list()
    if (!auth.isTeacher.value) {
      attempts.value = await attemptsApi.list()
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить назначения')
  } finally {
    if (!silent) {
      loading.value = false
    }
  }
}

async function loadGroups() {
  try {
    groups.value = await groupsApi.list()
  } catch {
    groups.value = []
  }
}

// Тикающие часы: статус задания («Ещё не открыто» → «Доступно», «Время истекло»)
// пересчитывается сам, чтобы страница обновлялась без ручной перезагрузки.
const now = ref(Date.now())
let clockTimer: ReturnType<typeof setInterval> | null = null
let refreshTimer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  void load()
  if (auth.isTeacher.value) {
    void loadGroups()
  }
  // Во время контрольной список попыток обновляется автоматически.
  refreshTimer = setInterval(() => {
    void load(true)
  }, 5 * 60 * 1000)
  clockTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})

onBeforeUnmount(() => {
  if (clockTimer) {
    clearInterval(clockTimer)
    clockTimer = null
  }
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
})

function openCreate() {
  editing.value = null
  formOpen.value = true
}

function openEdit(assignment: AssignmentResponse) {
  editing.value = assignment
  formOpen.value = true
}

function openAnalytics(assignment: AssignmentResponse) {
  router.push({ path: '/dashboard/analytics', query: { assignment: String(assignment.id) } })
}

function askDelete(assignment: AssignmentResponse) {
  selected.value = assignment
  confirmOpen.value = true
}

async function confirmDelete() {
  if (!selected.value) {
    return
  }
  deleting.value = true
  try {
    const res = await api.remove(selected.value.id)
    toast.add({ title: res.message, color: 'success' })
    confirmOpen.value = false
    selected.value = null
    await load()
  } catch (err) {
    toast.add({
      title: 'Не удалось отменить назначение',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    deleting.value = false
  }
}

function menuItems(assignment: AssignmentResponse): DropdownMenuItem[][] {
  return [
    [{
      label: 'Аналитика',
      icon: 'i-lucide-chart-column',
      onSelect: () => openAnalytics(assignment)
    }],
    [{
      label: 'Изменить настройки',
      icon: 'i-lucide-settings',
      onSelect: () => openEdit(assignment)
    }],
    [{
      label: 'Отменить назначение',
      icon: 'i-lucide-trash',
      color: 'error',
      onSelect: () => askDelete(assignment)
    }]
  ]
}

function variantLabel(assignment: AssignmentResponse): string {
  return assignmentDisplayTitle(assignment)
}

function modeLabel(mode: AssignmentMode): string {
  if (mode === 'trainer') {
    return 'Тренажёр'
  }
  if (mode === 'simulation') {
    return 'Станция КЕГЭ'
  }
  return 'Проверочная'
}

function modeIcon(mode: AssignmentMode): string {
  if (mode === 'trainer') {
    return 'i-lucide-dumbbell'
  }
  if (mode === 'simulation') {
    return 'i-lucide-monitor-check'
  }
  return 'i-lucide-clipboard-check'
}

function modeBadgeColor(mode: AssignmentMode): 'primary' | 'neutral' | 'info' {
  if (mode === 'trainer') {
    return 'primary'
  }
  if (mode === 'simulation') {
    return 'info'
  }
  return 'neutral'
}

function targetLabel(assignment: AssignmentResponse): string {
  return assignment.group_id != null
    ? `Группа: ${assignment.group_name ?? assignment.group_id}`
    : `Ученик: ${assignment.student_username ?? assignment.student_id}`
}

function limitLabel(assignment: AssignmentResponse): string {
  return assignment.max_attempts == null
    ? 'Без ограничений'
    : `${assignment.max_attempts} ${plural(assignment.max_attempts, 'попытка', 'попытки', 'попыток')}`
}

function attemptsUsed(assignment: AssignmentResponse): number {
  return attempts.value.filter(item => item.assignment_id === assignment.id).length
}

function hasUnfinishedAttempt(assignment: AssignmentResponse): boolean {
  return attempts.value.some(item => item.assignment_id === assignment.id && !item.is_finished)
}

interface AssignmentStatus {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  canStart: boolean
}

function statusOf(assignment: AssignmentResponse): AssignmentStatus {
  const current = now.value
  const start = parseUtc(assignment.start_time)?.getTime()
  const deadline = parseUtc(assignment.deadline)?.getTime()
  const assignmentAttempts = attempts.value.filter(item => item.assignment_id === assignment.id)
  // Незавершённая попытка имеет приоритет, если время ещё не истекло
  // окончательно: backend разрешает её продолжение (для trainer).
  const hasUnfinished = assignmentAttempts.some(item => !item.is_finished)
  if (start && current < start) {
    return { label: 'Ещё не открыто', color: 'warning', canStart: false }
  }
  if (deadline && current > deadline) {
    // Тренажёр: незавершённую попытку можно продолжить после дедлайна,
    // но новую после дедлайна начать нельзя.
    if (assignment.mode === 'trainer' && hasUnfinished) {
      return { label: 'Доступно', color: 'success', canStart: true }
    }
    return { label: 'Срок истёк, начать нельзя', color: 'error', canStart: false }
  }
  if (
    !hasUnfinished
    && assignment.max_attempts != null
    && assignmentAttempts.length >= assignment.max_attempts
  ) {
    return { label: 'Попытки исчерпаны', color: 'neutral', canStart: false }
  }
  return { label: 'Доступно', color: 'success', canStart: true }
}

function openAssignment(assignment: AssignmentResponse) {
  // Имитация экзамена открывается в отдельном полноэкранном маршруте без
  // дашборд-лэйаута: регистрация → инструкция → подтверждение → активация.
  if (assignment.mode === 'simulation' && !auth.isTeacher.value && statusOf(assignment).canStart) {
    router.push(`/exam/${assignment.id}`)
    return
  }
  router.push(`/dashboard/assignments/${assignment.id}`)
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          {{ auth.isTeacher.value ? 'Назначения' : 'Мои задания' }}
        </h1>
        <p class="text-sm text-muted">
          {{ auth.isTeacher.value
            ? 'Выдавайте варианты группам и ученикам, настраивайте сроки и число попыток.'
            : 'Задания, назначенные вам лично и на ваши группы.' }}
        </p>
      </div>

      <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
        <USelect
          v-if="auth.isTeacher.value"
          v-model="groupFilter"
          :items="groupItems"
          icon="i-lucide-users-round"
          aria-label="Фильтр по группе"
          class="w-full sm:w-48"
        />
        <USelect
          v-if="auth.isTeacher.value"
          v-model="modeFilter"
          :items="modeItems"
          icon="i-lucide-sliders-horizontal"
          aria-label="Фильтр по режиму"
          class="w-full sm:w-44"
        />
        <UInput
          v-model="search"
          placeholder="Поиск по варианту или назначению"
          icon="i-lucide-search"
          class="w-full sm:w-64"
        />
        <UButton
          label="Обновить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="outline"
          :loading="loading"
          @click="load()"
        />
        <UButton
          v-if="auth.isTeacher.value"
          label="Назначить вариант"
          icon="i-lucide-plus"
          color="primary"
          @click="openCreate"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => load() }]"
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

    <!-- Учитель/админ: таблица с управлением -->
    <template v-else-if="!errorMessage && auth.isTeacher.value">
      <div
        v-if="!teacherFiltered.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-calendar-clock"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ (search || groupFilter !== 'all' || modeFilter !== 'all') ? 'Ничего не найдено' : 'Назначений пока нет' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ (search || groupFilter !== 'all' || modeFilter !== 'all')
            ? 'Измените фильтры или поисковый запрос.'
            : 'Назначьте вариант группе или отдельному ученику.' }}
        </p>
        <UButton
          v-if="!search && groupFilter === 'all' && modeFilter === 'all'"
          class="mt-4"
          label="Назначить вариант"
          icon="i-lucide-plus"
          color="primary"
          @click="openCreate"
        />
      </div>

      <UCard
        v-else
        :ui="{ body: 'p-0 sm:p-0' }"
      >
        <template #header>
          <UBadge
            :label="`Всего: ${teacherFiltered.length}`"
            color="neutral"
            variant="subtle"
          />
        </template>

        <UTable
          v-model:sorting="sorting"
          :data="teacherFiltered"
          :columns="columns"
        >
          <template #variant-header="{ column }">
            <UButton
              label="Вариант"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #mode-header="{ column }">
            <UButton
              label="Режим"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #target-header="{ column }">
            <UButton
              label="Кому"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #created_at-header="{ column }">
            <UButton
              label="Дата назначения"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #window-header="{ column }">
            <UButton
              label="Доступен с / время окончания"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #attempts-header="{ column }">
            <UButton
              label="Попытки"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>
          <template #answers-header="{ column }">
            <UButton
              label="Ответы"
              :trailing-icon="sortIcon(column.getIsSorted())"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="column.getToggleSortingHandler()?.($event)"
            />
          </template>

          <template #variant-cell="{ row }">
            <div class="min-w-0">
              <p class="font-medium text-highlighted truncate">
                {{ variantLabel(row.original) }}
              </p>
              <p class="text-xs text-muted font-mono">
                #{{ row.original.id }}
              </p>
            </div>
          </template>

          <template #mode-cell="{ row }">
            <UBadge
              :label="modeLabel(row.original.mode)"
              :icon="modeIcon(row.original.mode)"
              :color="modeBadgeColor(row.original.mode)"
              variant="subtle"
            />
          </template>

          <template #target-cell="{ row }">
            <UBadge
              :label="targetLabel(row.original)"
              :icon="row.original.group_id != null ? 'i-lucide-users-round' : 'i-lucide-user'"
              color="neutral"
              variant="subtle"
            />
          </template>

          <template #created_at-cell="{ row }">
            <span class="text-sm text-toned">{{ formatDateTime(row.original.created_at) }}</span>
          </template>

          <template #window-cell="{ row }">
            <div class="text-sm">
              <p class="text-toned">
                Доступен с: {{ formatDateTime(row.original.start_time) }}
              </p>
              <p class="text-muted">
                Время окончания: {{ formatDateTime(row.original.deadline) }}
              </p>
              <p
                v-if="row.original.duration_minutes != null"
                class="text-muted"
              >
                Длительность: {{ row.original.duration_minutes }} мин
              </p>
            </div>
          </template>

          <template #attempts-cell="{ row }">
            <span class="text-sm text-toned">{{ limitLabel(row.original) }}</span>
          </template>

          <template #answers-cell="{ row }">
            <UBadge
              :label="row.original.show_answers ? 'Показываются' : 'Скрыты'"
              :color="row.original.show_answers ? 'success' : 'neutral'"
              variant="subtle"
            />
          </template>

          <template #actions-cell="{ row }">
            <div class="flex justify-end gap-1">
              <UButton
                label="Аналитика"
                icon="i-lucide-chart-column"
                color="neutral"
                variant="ghost"
                size="sm"
                @click="openAnalytics(row.original)"
              />
              <UButton
                label="Настройки"
                icon="i-lucide-settings"
                color="neutral"
                variant="ghost"
                size="sm"
                @click="openEdit(row.original)"
              />
              <UDropdownMenu :items="menuItems(row.original)">
                <UButton
                  icon="i-lucide-ellipsis-vertical"
                  color="neutral"
                  variant="ghost"
                  size="sm"
                  aria-label="Действия с назначением"
                />
              </UDropdownMenu>
            </div>
          </template>
        </UTable>
      </UCard>
    </template>

    <template v-else-if="!errorMessage">
      <!-- Ученик: карточки назначенных заданий -->
      <div
        v-if="filtered.length"
        class="flex flex-wrap items-center justify-between gap-3"
      >
        <UTabs
          :model-value="studentTab"
          :items="studentTabs"
          :content="false"
          color="primary"
          variant="pill"
          @update:model-value="value => studentTab = value as StudentTab"
        />
        <UButton
          v-if="studentVisible.length"
          :label="studentSortDescending ? 'Сначала новые' : 'Сначала старые'"
          :icon="studentSortDescending ? 'i-lucide-arrow-down-wide-narrow' : 'i-lucide-arrow-up-wide-narrow'"
          :aria-label="`Сортировка по дате назначения: ${studentSortDescending ? 'сначала новые' : 'сначала старые'}`"
          color="neutral"
          variant="outline"
          size="sm"
          @click="studentSortDescending = !studentSortDescending"
        />
      </div>

      <div
        v-if="!filtered.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-clipboard-list"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ search ? 'Ничего не найдено' : 'Пока нет назначенных заданий' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ search ? 'Измените поисковый запрос.' : 'Когда преподаватель назначит вариант, он появится здесь.' }}
        </p>
      </div>

      <div
        v-else-if="!studentVisible.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-inbox"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          В этой вкладке пусто
        </p>
        <p class="text-sm text-muted mt-1">
          Выберите другую вкладку, чтобы увидеть остальные задания.
        </p>
      </div>

      <div
        v-else
        class="grid gap-4 lg:grid-cols-2"
      >
        <UCard
          v-for="assignment in studentSorted"
          :key="assignment.id"
        >
          <template #header>
            <div class="flex items-start justify-between gap-3">
              <div class="min-w-0">
                <h3 class="font-semibold text-highlighted truncate">
                  {{ variantLabel(assignment) }}
                </h3>
                <p class="text-sm text-muted flex items-center gap-1.5">
                  <UIcon
                    :name="assignment.group_id != null ? 'i-lucide-users-round' : 'i-lucide-user'"
                    class="size-3.5"
                  />
                  {{ assignment.group_id != null
                    ? (assignment.group_name ?? 'Групповое задание')
                    : 'Персональное задание' }}
                </p>
              </div>
              <UBadge
                :label="statusOf(assignment).label"
                :color="statusOf(assignment).color"
                variant="subtle"
              />
            </div>
          </template>

          <div class="space-y-2 text-sm">
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                :name="modeIcon(assignment.mode)"
                class="size-4 text-muted shrink-0"
              />
              <span>{{ modeLabel(assignment.mode) }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-calendar-clock"
                class="size-4 text-muted shrink-0"
              />
              <span>Доступен с: {{ formatDateTime(assignment.start_time) }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-calendar-x"
                class="size-4 text-muted shrink-0"
              />
              <span>Время окончания: {{ formatDateTime(assignment.deadline) }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-repeat"
                class="size-4 text-muted shrink-0"
              />
              <span>
                Попыток использовано: {{ attemptsUsed(assignment) }}{{ assignment.max_attempts != null ? ` из ${assignment.max_attempts}` : '' }}
              </span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                :name="assignment.show_answers ? 'i-lucide-eye' : 'i-lucide-eye-off'"
                class="size-4 text-muted shrink-0"
              />
              <span>{{ assignment.show_answers
                ? 'Правильные ответы показываются после сдачи'
                : 'Правильные ответы скрыты' }}</span>
            </div>
          </div>

          <template #footer>
            <UButton
              :label="assignment.mode === 'simulation'
                ? (hasUnfinishedAttempt(assignment) ? 'Продолжить экзамен' : 'Открыть станцию')
                : 'Начать прохождение'"
              :icon="assignment.mode === 'simulation' ? 'i-lucide-monitor-check' : 'i-lucide-play'"
              color="primary"
              block
              :disabled="!statusOf(assignment).canStart"
              @click="openAssignment(assignment)"
            />
          </template>
        </UCard>
      </div>
    </template>

    <AssignmentModal
      v-model:open="formOpen"
      :assignment="editing"
      @saved="load()"
    />

    <ConfirmModal
      v-model:open="confirmOpen"
      title="Отменить назначение?"
      :description="selected
        ? `Назначение «${variantLabel(selected)}» для «${targetLabel(selected)}» будет отменено. История попыток учеников сохранится.`
        : undefined"
      confirm-label="Отменить назначение"
      confirm-color="error"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>
