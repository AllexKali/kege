<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { AssignmentMode, AssignmentResponse, AttemptSummary } from '~/types/api'

definePageMeta({ title: 'Назначения' })

const auth = useAuth()
const api = useAssignmentsApi()
const attemptsApi = useAttemptsApi()
const router = useRouter()
const toast = useToast()

const items = ref<AssignmentResponse[]>([])
const attempts = ref<AttemptSummary[]>([])
const loading = ref(false)
const errorMessage = ref('')

const formOpen = ref(false)
const confirmOpen = ref(false)
const deleting = ref(false)
const editing = ref<AssignmentResponse | null>(null)
const selected = ref<AssignmentResponse | null>(null)

const search = ref('')
// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'variant', desc: false }])

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return items.value
  }
  return items.value.filter((item) => {
    const variant = (item.variant_title ?? `Вариант #${item.test_template_id}`).toLowerCase()
    const target = (item.group_name ?? item.student_username ?? '').toLowerCase()
    return variant.includes(term) || target.includes(term)
  })
})

const columns: TableColumn<AssignmentResponse>[] = [
  {
    id: 'variant',
    header: 'Вариант',
    enableSorting: true,
    accessorFn: row => row.variant_title ?? `Вариант #${row.test_template_id}`
  },
  { id: 'mode', header: 'Режим' },
  { id: 'target', header: 'Кому' },
  { id: 'window', header: 'Открытие / дедлайн' },
  { id: 'attempts', header: 'Попытки' },
  { id: 'answers', header: 'Ответы' },
  { id: 'actions', header: '' }
]

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await api.list()
    if (!auth.isTeacher.value) {
      attempts.value = await attemptsApi.list()
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить назначения')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function openCreate() {
  editing.value = null
  formOpen.value = true
}

function openEdit(assignment: AssignmentResponse) {
  editing.value = assignment
  formOpen.value = true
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
  return assignment.variant_title ?? `Вариант #${assignment.test_template_id}`
}

function modeLabel(mode: AssignmentMode): string {
  return mode === 'trainer' ? 'Тренажёр' : 'Проверочная'
}

function modeIcon(mode: AssignmentMode): string {
  return mode === 'trainer' ? 'i-lucide-dumbbell' : 'i-lucide-clipboard-check'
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

interface AssignmentStatus {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  canStart: boolean
}

function statusOf(assignment: AssignmentResponse): AssignmentStatus {
  const now = Date.now()
  const start = parseUtc(assignment.start_time)?.getTime()
  const deadline = parseUtc(assignment.deadline)?.getTime()
  if (start && now < start) {
    return { label: 'Ещё не открыто', color: 'warning', canStart: false }
  }
  if (deadline && now > deadline) {
    return { label: 'Срок истёк', color: 'error', canStart: false }
  }
  if (assignment.max_attempts != null && attemptsUsed(assignment) >= assignment.max_attempts) {
    return { label: 'Попытки исчерпаны', color: 'neutral', canStart: false }
  }
  return { label: 'Доступно', color: 'success', canStart: true }
}

function openAssignment(assignment: AssignmentResponse) {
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

      <div class="flex items-center gap-2">
        <UInput
          v-model="search"
          placeholder="Поиск по варианту или назначению"
          icon="i-lucide-search"
          class="w-full sm:w-64"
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
    <template v-else-if="auth.isTeacher.value">
      <div
        v-if="!filtered.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-calendar-clock"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ search ? 'Ничего не найдено' : 'Назначений пока нет' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ search ? 'Измените поисковый запрос.' : 'Назначьте вариант группе или отдельному ученику.' }}
        </p>
        <UButton
          v-if="!search"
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
            :label="`Всего: ${filtered.length}`"
            color="neutral"
            variant="subtle"
          />
        </template>

        <UTable
          v-model:sorting="sorting"
          :data="filtered"
          :columns="columns"
        >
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
              :color="row.original.mode === 'trainer' ? 'primary' : 'neutral'"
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

          <template #window-cell="{ row }">
            <div class="text-sm">
              <p class="text-toned">
                Открытие: {{ formatDateTime(row.original.start_time) }}
              </p>
              <p class="text-muted">
                Дедлайн: {{ formatDateTime(row.original.deadline) }}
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

    <!-- Ученик: карточки назначенных заданий -->
    <template v-else>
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
        v-else
        class="grid gap-4 lg:grid-cols-2"
      >
        <UCard
          v-for="assignment in filtered"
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
              <span>Открытие: {{ formatDateTime(assignment.start_time) }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-calendar-x"
                class="size-4 text-muted shrink-0"
              />
              <span>Дедлайн: {{ formatDateTime(assignment.deadline) }}</span>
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
              label="Начать прохождение"
              icon="i-lucide-play"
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
      @saved="load"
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
