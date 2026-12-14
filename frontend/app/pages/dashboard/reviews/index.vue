<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type {
  GroupResponse,
  ReviewQueueItem,
  Subject,
  UserResponse,
  VariantResponse
} from '~/types/api'
import { sortableHeader } from '~/utils/table'

/**
 * Очередь проверки Части 2 (ТЗ, раздел 10.1).
 *
 * Показывает развёрнутые ответы, ожидающие ручной проверки. Ответы Части 1
 * проверяются автоматически и появляются здесь только при наличии файлов, кода
 * или комментария — для необязательного комментария учителя. Незавершённые
 * попытки видны сразу после сохранения ответа. Завершённые проверки скрыты в
 * архиве; доступны фильтры по предмету, группе, ученику и варианту.
 */
definePageMeta({ title: 'К проверке', roles: ['teacher', 'admin'] })

const reviewsApi = useReviewsApi()
const groupsApi = useGroupsApi()
const subjectsApi = useSubjectsApi()
const usersApi = useUsersApi()
const variantsApi = useVariantsApi()
const errorMessage = ref('')
const loading = ref(false)

const items = ref<ReviewQueueItem[]>([])
const total = ref(0)
const pending = ref(0)
const reviewed = ref(0)
const pendingPart2 = ref(0)
const reviewedPart2 = ref(0)
const part1Comments = ref(0)
const offset = ref(0)
const pageSize = 25

const groups = ref<GroupResponse[]>([])
const subjects = ref<Subject[]>([])
const students = ref<UserResponse[]>([])
const variants = ref<VariantResponse[]>([])

const subject = ref<string | undefined>(undefined)
const groupId = ref<number | undefined>(undefined)
const studentId = ref<string | undefined>(undefined)
const variantId = ref<number | undefined>(undefined)
const reviewState = ref<'active' | 'done' | 'all'>('active')
const hasAttachments = ref<boolean | undefined>(undefined)
const hasCode = ref<boolean | undefined>(undefined)
const hasComment = ref<boolean | undefined>(undefined)
const taskNumber = ref<number | undefined>(undefined)
const search = ref('')

function setTaskNumber(value: string | number | undefined) {
  const parsed = Number(value)
  taskNumber.value = Number.isFinite(parsed) && parsed > 0 ? parsed : undefined
}

// Переход из аналитики: сразу показываем ответы конкретного ученика по
// выбранному варианту, чтобы не искать их в общей очереди вручную.
const route = useRoute()
const presetStudentId = typeof route.query.student_id === 'string'
  ? route.query.student_id
  : undefined
const presetVariantRaw = Number(route.query.test_template_id)
const presetVariantId = Number.isFinite(presetVariantRaw) && presetVariantRaw > 0
  ? presetVariantRaw
  : undefined
if (presetStudentId) {
  studentId.value = presetStudentId
}
if (presetVariantId != null) {
  variantId.value = presetVariantId
}
const presetState = route.query.review_state
if (presetState === 'active' || presetState === 'done' || presetState === 'all') {
  reviewState.value = presetState
}

const columns: TableColumn<ReviewQueueItem>[] = [
  { id: 'student', header: sortableHeader('Ученик'), enableSorting: true, accessorFn: row => row.student_username ?? '' },
  { id: 'variant', header: sortableHeader('Вариант'), enableSorting: true, accessorFn: row => row.variant_title ?? '' },
  { id: 'task', header: sortableHeader('Задание'), enableSorting: true, accessorFn: row => row.task_number },
  { id: 'subject', header: sortableHeader('Предмет'), enableSorting: true, accessorFn: row => row.subject ?? '' },
  { id: 'submitted', header: sortableHeader('Сдача'), enableSorting: true, accessorFn: row => row.submitted_at ?? row.answered_at ?? '' },
  { id: 'status', header: sortableHeader('Статус'), enableSorting: true, accessorFn: row => row.review_status },
  { id: 'actions', header: '' }
]

const sorting = ref([{ id: 'submitted', desc: true }])

const subjectItems = computed(() => [
  { label: 'Все предметы', value: undefined },
  ...subjects.value.map(item => ({ label: item.name, value: item.code }))
])

const groupItems = computed(() => [
  { label: 'Все группы', value: undefined },
  ...groups.value.map(item => ({ label: item.name, value: item.id }))
])

const studentItems = computed(() => [
  { label: 'Все ученики', value: undefined },
  ...students.value.map(item => ({ label: item.username, value: item.id }))
])

const variantItems = computed(() => [
  { label: 'Все варианты', value: undefined },
  ...variants.value.map(item => ({
    label: `${item.title} · №${item.id}`,
    value: item.id
  }))
])

const reviewStateItems = [
  { label: 'Активные', value: 'active' },
  { label: 'Архив', value: 'done' },
  { label: 'Все', value: 'all' }
]

const boolFilterItems = [
  { label: 'Все', value: undefined },
  { label: 'Только с', value: true },
  { label: 'Только без', value: false }
]

const filtered = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query) {
    return items.value
  }
  return items.value.filter(item =>
    (item.student_username ?? '').toLowerCase().includes(query)
    || (item.variant_title ?? '').toLowerCase().includes(query)
    || String(item.task_number).includes(query)
  )
})

interface StatusMeta {
  label: string
  color: 'success' | 'warning' | 'neutral'
  icon: string
}

function statusMeta(
  status: ReviewQueueItem['review_status'],
  part: number
): StatusMeta {
  if (status === 'done') {
    return {
      label: part === 1 ? 'Прокомментировано' : 'Проверено',
      color: 'success',
      icon: 'i-lucide-check'
    }
  }
  if (status === 'draft') {
    return { label: 'Черновик', color: 'neutral', icon: 'i-lucide-pencil' }
  }
  // Часть 1 уже оценена автопроверкой: строка ждёт лишь необязательного
  // комментария учителя, а не ручной проверки.
  if (part === 1) {
    return { label: 'Автопроверка', color: 'success', icon: 'i-lucide-bot' }
  }
  return { label: 'Не проверено', color: 'warning', icon: 'i-lucide-clock' }
}

function subjectLabel(code: string | null): string {
  if (!code) {
    return '—'
  }
  return subjects.value.find(item => item.code === code)?.name ?? code
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const response = await reviewsApi.queue({
      subject: subject.value,
      group_id: groupId.value,
      student_id: studentId.value,
      test_template_id: variantId.value,
      review_state: reviewState.value,
      has_attachments: hasAttachments.value,
      has_code: hasCode.value,
      has_comment: hasComment.value,
      task_number: taskNumber.value || undefined,
      limit: pageSize,
      offset: offset.value
    })
    items.value = response.items
    total.value = response.total
    pending.value = response.pending
    reviewed.value = response.reviewed
    pendingPart2.value = response.pending_part2 ?? response.pending
    reviewedPart2.value = response.reviewed_part2 ?? response.reviewed
    part1Comments.value = response.part1_comments ?? response.items.filter(item => item.part === 1 && item.review_status === 'done').length
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить очередь проверки')
  } finally {
    loading.value = false
  }
}

/** Все ученики учителя: backend отдаёт не больше 200 за запрос. */
async function loadAllStudents(): Promise<UserResponse[]> {
  const pageSize = 200
  const first = await usersApi.list({ role: 'student', limit: pageSize })
  const items = [...first.items]
  for (let offset = items.length; offset < first.total; offset += pageSize) {
    const page = await usersApi.list({ role: 'student', limit: pageSize, offset })
    if (!page.items.length) {
      break
    }
    items.push(...page.items)
  }
  return items
}

async function loadFilters() {
  try {
    const [groupList, subjectList, studentList, variantList] = await Promise.all([
      groupsApi.list(),
      subjectsApi.list(),
      loadAllStudents(),
      variantsApi.list()
    ])
    groups.value = groupList
    subjects.value = subjectList
    students.value = studentList
    variants.value = variantList
  } catch {
    // Фильтры не критичны — очередь всё равно доступна.
  }
}

onMounted(() => {
  loadFilters()
  load()
})

watch(
  [subject, groupId, studentId, variantId, taskNumber, reviewState, hasAttachments, hasCode, hasComment],
  () => {
    offset.value = 0
    load()
  }
)

const page = computed(() => Math.floor(offset.value / pageSize) + 1)
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
function changePage(next: number) {
  offset.value = Math.min(Math.max(0, next * pageSize), Math.max(0, (pageCount.value - 1) * pageSize))
  load()
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          К проверке
        </h1>
        <p class="text-sm text-muted">
          Часть 2 ждёт ручной проверки, а вопросы и файлы Части 1 видны сразу
          после сохранения — ещё до сдачи варианта. Завершённое хранится в архиве.
        </p>
      </div>
      <UInput
        v-model="search"
        placeholder="Поиск по ученику или варианту"
        icon="i-lucide-search"
        class="w-full sm:w-64"
      />
    </div>

    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <UCard>
        <p class="text-3xl font-semibold text-highlighted">
          {{ total }}
        </p>
        <p class="text-sm text-muted">
          Показано ответов
        </p>
      </UCard>
      <UCard>
        <p class="text-3xl font-semibold text-warning">
          {{ pendingPart2 }}
        </p>
        <p class="text-sm text-muted">
          Ждут ручной проверки
        </p>
      </UCard>
      <UCard>
        <p class="text-3xl font-semibold text-success">
          {{ reviewedPart2 }}
        </p>
        <p class="text-sm text-muted">
          Завершено Части 2
        </p>
      </UCard>
      <UCard>
        <p class="text-3xl font-semibold text-primary">
          {{ part1Comments }}
        </p>
        <p class="text-sm text-muted">
          Комментарии Части 1
        </p>
      </UCard>
    </div>

    <div class="flex items-center justify-between gap-3 text-sm text-muted">
      <span>Страница {{ page }} из {{ pageCount }}</span>
      <div class="flex gap-2">
        <UButton
          label="Назад"
          icon="i-lucide-chevron-left"
          color="neutral"
          variant="outline"
          :disabled="page <= 1"
          aria-label="Предыдущая страница"
          @click="changePage(page - 2)"
        />
        <UButton
          label="Вперёд"
          trailing-icon="i-lucide-chevron-right"
          color="neutral"
          variant="outline"
          :disabled="page >= pageCount"
          aria-label="Следующая страница"
          @click="changePage(page)"
        />
      </div>
    </div>

    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <USelect
        v-model="reviewState"
        :items="reviewStateItems"
        icon="i-lucide-archive"
        class="w-full"
        aria-label="Активные или архив"
      />
      <USelect
        v-model="studentId"
        :items="studentItems"
        icon="i-lucide-user-round"
        class="w-full"
      />
      <USelect
        v-model="variantId"
        :items="variantItems"
        icon="i-lucide-files"
        class="w-full"
      />
      <USelect
        v-model="subject"
        :items="subjectItems"
        icon="i-lucide-book-open"
        class="w-full"
      />
      <UInput
        :model-value="taskNumber == null ? '' : String(taskNumber)"
        type="number"
        min="1"
        placeholder="№ задания"
        aria-label="Номер задания"
        @update:model-value="setTaskNumber"
      />
      <USelect
        v-model="groupId"
        :items="groupItems"
        icon="i-lucide-users-round"
        class="w-full"
      />
      <USelect
        v-model="hasAttachments"
        :items="boolFilterItems"
        icon="i-lucide-paperclip"
        class="w-full"
        placeholder="Файлы"
      />
      <USelect
        v-model="hasCode"
        :items="boolFilterItems"
        icon="i-lucide-code"
        class="w-full"
        placeholder="Код"
      />
      <USelect
        v-model="hasComment"
        :items="boolFilterItems"
        icon="i-lucide-message-square"
        class="w-full"
        placeholder="Комментарий"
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

    <template v-else-if="!errorMessage">
      <div
        v-if="!filtered.length"
        class="rounded-xl border border-dashed border-default p-10 text-center"
      >
        <UIcon
          name="i-lucide-clipboard-check"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ reviewState === 'active' ? 'Активной работы нет' : 'Ответы не найдены' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ reviewState === 'active'
            ? 'Новые вопросы и развёрнутые ответы появятся здесь сразу после сохранения.'
            : (reviewState === 'done'
              ? 'В архиве пока нет завершённых проверок и комментариев.'
              : 'Измените или сбросьте фильтры.') }}
        </p>
      </div>

      <UCard
        v-else
        :ui="{ body: 'p-0 sm:p-0' }"
      >
        <UTable
          v-model:sorting="sorting"
          :data="filtered"
          :columns="columns"
        >
          <template #student-cell="{ row }">
            <div class="min-w-0">
              <p class="font-medium text-highlighted truncate">
                {{ row.original.student_username ?? row.original.student_id }}
              </p>
              <p
                v-if="row.original.group_name"
                class="text-xs text-muted"
              >
                {{ row.original.group_name }}
              </p>
              <div class="mt-1 flex flex-wrap gap-1">
                <UBadge
                  v-if="row.original.has_attachments"
                  label="файл"
                  icon="i-lucide-paperclip"
                  color="primary"
                  variant="subtle"
                  size="xs"
                />
                <UBadge
                  v-if="row.original.has_code"
                  label="код"
                  icon="i-lucide-code"
                  color="neutral"
                  variant="subtle"
                  size="xs"
                />
                <UBadge
                  v-if="row.original.has_comment"
                  label="вопрос"
                  icon="i-lucide-message-square"
                  color="warning"
                  variant="subtle"
                  size="xs"
                />
              </div>
            </div>
          </template>

          <template #variant-cell="{ row }">
            <div class="min-w-0">
              <p class="text-toned truncate">
                {{ row.original.variant_title ?? `Вариант #${row.original.test_template_id}` }}
              </p>
              <p class="text-xs text-muted font-mono">
                #{{ row.original.test_template_id }}
              </p>
            </div>
          </template>

          <template #task-cell="{ row }">
            <UBadge
              :label="`№${row.original.task_number}`"
              color="neutral"
              variant="subtle"
            />
          </template>

          <template #subject-cell="{ row }">
            <span class="text-sm text-toned">{{ subjectLabel(row.original.subject) }}</span>
          </template>

          <template #submitted-cell="{ row }">
            <div v-if="row.original.submitted_at">
              <span class="text-sm text-toned">{{ formatDateTime(row.original.submitted_at) }}</span>
            </div>
            <div
              v-else
              class="space-y-1"
            >
              <UBadge
                label="В работе"
                color="info"
                variant="subtle"
                size="sm"
              />
              <p class="text-xs text-muted whitespace-nowrap">
                сохранено {{ formatDateTime(row.original.answered_at) }}
              </p>
            </div>
          </template>

          <template #status-cell="{ row }">
            <UBadge
              :label="statusMeta(row.original.review_status, row.original.part).label"
              :color="statusMeta(row.original.review_status, row.original.part).color"
              :icon="statusMeta(row.original.review_status, row.original.part).icon"
              variant="subtle"
            />
          </template>

          <template #actions-cell="{ row }">
            <div class="flex justify-end">
              <UButton
                :label="row.original.review_status === 'done'
                  ? 'Открыть'
                  : (row.original.part === 1 ? 'Прокомментировать' : 'Проверить')"
                icon="i-lucide-clipboard-check"
                color="primary"
                variant="ghost"
                size="sm"
                :to="`/dashboard/reviews/${row.original.answer_id}`"
              />
            </div>
          </template>
        </UTable>
      </UCard>
    </template>
  </div>
</template>
