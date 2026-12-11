<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type { GroupResponse, ReviewQueueItem, Subject } from '~/types/api'
import { sortableHeader } from '~/utils/table'

/**
 * Очередь проверки Части 2 (ТЗ, раздел 10.1).
 *
 * Показывает развёрнутые ответы, ожидающие ручной проверки. Ответы Части 1
 * проверяются автоматически и появляются здесь только при наличии файлов, кода
 * или комментария — для необязательного комментария учителя. Фильтры: предмет,
 * группа и признак «только непроверенные».
 */
definePageMeta({ title: 'К проверке', roles: ['teacher', 'admin'] })

const reviewsApi = useReviewsApi()
const groupsApi = useGroupsApi()
const subjectsApi = useSubjectsApi()
const errorMessage = ref('')
const loading = ref(false)

const items = ref<ReviewQueueItem[]>([])
const total = ref(0)
const pending = ref(0)
const reviewed = ref(0)

const groups = ref<GroupResponse[]>([])
const subjects = ref<Subject[]>([])

const subject = ref<string | undefined>(undefined)
const groupId = ref<number | undefined>(undefined)
const onlyPending = ref(true)
const hasAttachments = ref<boolean | undefined>(undefined)
const hasCode = ref<boolean | undefined>(undefined)
const hasComment = ref<boolean | undefined>(undefined)
const search = ref('')

const columns: TableColumn<ReviewQueueItem>[] = [
  { id: 'student', header: sortableHeader('Ученик'), enableSorting: true, accessorFn: row => row.student_username ?? '' },
  { id: 'variant', header: sortableHeader('Вариант'), enableSorting: true, accessorFn: row => row.variant_title ?? '' },
  { id: 'task', header: sortableHeader('Задание'), enableSorting: true, accessorFn: row => row.task_number },
  { id: 'subject', header: sortableHeader('Предмет'), enableSorting: true, accessorFn: row => row.subject ?? '' },
  { id: 'submitted', header: sortableHeader('Сдано'), enableSorting: true, accessorFn: row => row.submitted_at ?? '' },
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
    return { label: 'Проверено', color: 'success', icon: 'i-lucide-check' }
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
      only_pending: onlyPending.value,
      has_attachments: hasAttachments.value,
      has_code: hasCode.value,
      has_comment: hasComment.value
    })
    items.value = response.items
    total.value = response.total
    pending.value = response.pending
    reviewed.value = response.reviewed
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить очередь проверки')
  } finally {
    loading.value = false
  }
}

async function loadFilters() {
  try {
    const [groupList, subjectList] = await Promise.all([
      groupsApi.list(),
      subjectsApi.list()
    ])
    groups.value = groupList
    subjects.value = subjectList
  } catch {
    // Фильтры не критичны — очередь всё равно доступна.
  }
}

onMounted(() => {
  loadFilters()
  load()
})

watch([subject, groupId, onlyPending, hasAttachments, hasCode, hasComment], load)
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          К проверке
        </h1>
        <p class="text-sm text-muted">
          Ответы Части 2, ожидающие ручной проверки. Часть 1 проверяется
          автоматически — здесь её можно только прокомментировать.
        </p>
      </div>
      <UInput
        v-model="search"
        placeholder="Поиск по ученику или варианту"
        icon="i-lucide-search"
        class="w-full sm:w-64"
      />
    </div>

    <div class="grid gap-4 sm:grid-cols-3">
      <UCard>
        <p class="text-3xl font-semibold text-highlighted">
          {{ total }}
        </p>
        <p class="text-sm text-muted">
          Всего ответов
        </p>
      </UCard>
      <UCard>
        <p class="text-3xl font-semibold text-warning">
          {{ pending }}
        </p>
        <p class="text-sm text-muted">
          Ожидают проверки
        </p>
      </UCard>
      <UCard>
        <p class="text-3xl font-semibold text-success">
          {{ reviewed }}
        </p>
        <p class="text-sm text-muted">
          Проверено
        </p>
      </UCard>
    </div>

    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <USelect
        v-model="subject"
        :items="subjectItems"
        icon="i-lucide-book-open"
        class="w-full"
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
      <USwitch
        v-model="onlyPending"
        label="Только непроверенные"
        class="self-center"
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
          Проверять нечего
        </p>
        <p class="text-sm text-muted mt-1">
          {{ onlyPending
            ? 'Все развёрнутые ответы проверены.'
            : 'Пока нет ответов Части 2.' }}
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
            <span class="text-sm text-toned">{{ formatDateTime(row.original.submitted_at) }}</span>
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
