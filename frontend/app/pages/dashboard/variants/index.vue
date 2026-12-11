<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { FipiImportResponse, Subject, VariantResponse, VariantScope } from '~/types/api'
import { sortableHeader } from '~/utils/table'

definePageMeta({ title: 'Варианты (КИМ)', roles: ['teacher', 'admin'] })

const api = useVariantsApi()
const constructorApi = useConstructorApi()
const subjectsApi = useSubjectsApi()
const router = useRouter()
const toast = useToast()
const { user, isAdmin } = useAuth()

const sharedItems = ref<VariantResponse[]>([])
const personalItems = ref<VariantResponse[]>([])
const activeScope = ref<VariantScope>('shared')
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')
const subjects = ref<Subject[]>([])
const subjectFilter = ref<string>('all')

const importOpen = ref(false)
const jsonImportOpen = ref(false)
const fipiImportOpen = ref(false)
const createOpen = ref(false)
const confirmOpen = ref(false)
const forceMode = ref(false)
const conflictMessage = ref('')
const deleting = ref(false)
const duplicating = ref(false)
const selected = ref<VariantResponse | null>(null)

const renameOpen = ref(false)
const renameValue = ref('')
const renaming = ref(false)
const renameTarget = ref<VariantResponse | null>(null)

const assignOpen = ref(false)
const assignVariantId = ref<number | null>(null)

const columns: TableColumn<VariantResponse>[] = [
  { accessorKey: 'id', header: sortableHeader('№'), enableSorting: true },
  { accessorKey: 'external_kim', header: sortableHeader('КИМ'), enableSorting: true },
  { accessorKey: 'title', header: sortableHeader('Название'), enableSorting: true },
  { id: 'subject', header: 'Предмет' },
  { id: 'tasks', header: sortableHeader('Заданий'), enableSorting: true, accessorFn: row => row.tasks_count },
  { id: 'author', header: sortableHeader('Автор'), enableSorting: true, accessorFn: row => row.author_username ?? '—' },
  { accessorKey: 'created_at', header: sortableHeader('Импортирован'), enableSorting: true },
  { id: 'actions', header: '' }
]

// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'created_at', desc: true }])

const tabItems = computed(() => [
  { label: `Общие (${sharedItems.value.length})`, value: 'shared', icon: 'i-lucide-globe' },
  { label: `Личные (${personalItems.value.length})`, value: 'personal', icon: 'i-lucide-lock' }
])

/** Варианты текущей вкладки. */
const items = computed(() =>
  activeScope.value === 'shared' ? sharedItems.value : personalItems.value
)

const subjectOptions = computed(() => [
  { label: 'Все предметы', value: 'all' },
  ...subjects.value.map(subject => ({ label: subject.name, value: subject.code }))
])

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return items.value
  }
  return items.value.filter(item =>
    item.title.toLowerCase().includes(term)
    || String(item.external_kim ?? '').includes(term)
  )
})

/** Может ли текущий пользователь менять доступ/название варианта. */
function canManage(variant: VariantResponse): boolean {
  return isAdmin.value || (!!user.value && variant.author_id === user.value.id)
}

const emptyTitle = computed(() => {
  if (search.value) {
    return 'Ничего не найдено'
  }
  return activeScope.value === 'shared' ? 'Общих вариантов пока нет' : 'Личных вариантов пока нет'
})

const emptyHint = computed(() => {
  if (search.value) {
    return 'Измените поисковый запрос.'
  }
  return activeScope.value === 'shared'
    ? 'Общие варианты видят все учителя. Импортируйте вариант и отметьте «Сделать общим».'
    : 'Личные варианты видите только вы. Импортируйте вариант по номеру КИМ с kompege.ru.'
})

const deleteDescription = computed(() => {
  if (!selected.value) {
    return undefined
  }
  if (forceMode.value) {
    return `${conflictMessage.value} История попыток учеников будет удалена безвозвратно.`
  }
  return `Вариант «${selected.value.title}» будет удалён. При необходимости его можно импортировать заново по номеру КИМ.`
})

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const subject = subjectFilter.value === 'all' ? undefined : subjectFilter.value
    const [shared, personal] = await Promise.all([
      api.list('shared', subject),
      api.list('personal', subject)
    ])
    sharedItems.value = shared
    personalItems.value = personal
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить варианты')
  } finally {
    loading.value = false
  }
}

/** Справочник предметов для фильтра (не критичен для страницы). */
async function loadSubjects() {
  try {
    subjects.value = await subjectsApi.list()
  } catch {
    subjects.value = []
  }
}

onMounted(() => {
  load()
  loadSubjects()
})

watch(subjectFilter, load)

function onImported() {
  load()
}

/** После импорта из ФИПИ открываем вариант: нужно заполнить ключи и опубликовать. */
function onFipiImported(res: FipiImportResponse) {
  router.push(`/dashboard/variants/${res.test_template_id}`)
}

function openVariant(variant: VariantResponse) {
  router.push(`/dashboard/variants/${variant.id}`)
}

/** После создания пустого варианта сразу переходим к наполнению заданиями. */
function onVariantCreated(variantId: number) {
  router.push(`/dashboard/variants/${variantId}`)
}

function askDelete(variant: VariantResponse) {
  selected.value = variant
  forceMode.value = false
  conflictMessage.value = ''
  confirmOpen.value = true
}

function openRename(variant: VariantResponse) {
  renameTarget.value = variant
  renameValue.value = variant.title
  renameOpen.value = true
}

function openAssign(variant: VariantResponse) {
  if (!variant.is_published) {
    toast.add({
      title: 'Вариант в черновике',
      description: 'Заполните ответы на задания и опубликуйте вариант перед назначением.',
      color: 'warning'
    })
    return
  }
  assignVariantId.value = variant.id
  assignOpen.value = true
}

/** Дублировать вариант вместе с заданиями (ТЗ, раздел 8). */
async function duplicateVariant(variant: VariantResponse) {
  duplicating.value = true
  try {
    const copy = await constructorApi.duplicateVariant(variant.id)
    toast.add({
      title: 'Вариант продублирован',
      description: copy.title,
      color: 'success'
    })
    await load()
  } catch (err) {
    toast.add({
      title: 'Не удалось продублировать вариант',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    duplicating.value = false
  }
}

async function confirmRename() {
  const target = renameTarget.value
  const title = renameValue.value.trim()
  if (!target || !title) {
    return
  }
  renaming.value = true
  try {
    await api.rename(target.id, title)
    toast.add({ title: 'Название обновлено', color: 'success' })
    renameOpen.value = false
    renameTarget.value = null
    await load()
  } catch (err) {
    toast.add({
      title: 'Не удалось переименовать вариант',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    renaming.value = false
  }
}

function httpStatus(err: unknown): number | undefined {
  const e = err as { status?: number, statusCode?: number, response?: { status?: number } }
  return e?.status ?? e?.statusCode ?? e?.response?.status
}

async function confirmDelete() {
  if (!selected.value) {
    return
  }
  deleting.value = true
  try {
    const res = await api.remove(selected.value.id, forceMode.value)
    toast.add({
      title: res.message,
      description: res.deleted_attempts ? `Удалено попыток: ${res.deleted_attempts}` : undefined,
      color: 'success'
    })
    confirmOpen.value = false
    selected.value = null
    forceMode.value = false
    await load()
  } catch (err) {
    if (httpStatus(err) === 409) {
      forceMode.value = true
      conflictMessage.value = apiErrorMessage(err)
    } else {
      toast.add({
        title: 'Не удалось удалить вариант',
        description: apiErrorMessage(err),
        color: 'error'
      })
      confirmOpen.value = false
    }
  } finally {
    deleting.value = false
  }
}

async function toggleVisibility(variant: VariantResponse) {
  const next = !variant.is_public
  try {
    await api.setVisibility(variant.id, next)
    toast.add({
      title: next ? 'Вариант теперь общий' : 'Вариант теперь личный',
      description: next ? 'Его видят все учителя.' : 'Его видите только вы.',
      color: 'success'
    })
    await load()
  } catch (err) {
    toast.add({
      title: 'Не удалось изменить доступ',
      description: apiErrorMessage(err),
      color: 'error'
    })
  }
}

function menuItems(variant: VariantResponse): DropdownMenuItem[][] {
  const primary: DropdownMenuItem[] = [
    {
      label: 'Открыть',
      icon: 'i-lucide-eye',
      onSelect: () => openVariant(variant)
    },
    {
      label: 'Назначить',
      icon: 'i-lucide-send',
      onSelect: () => openAssign(variant)
    },
    {
      label: 'Дублировать',
      icon: 'i-lucide-copy',
      disabled: duplicating.value,
      onSelect: () => duplicateVariant(variant)
    }
  ]

  // Переименование, смена доступа и удаление — только для своих вариантов (или администратора).
  if (!canManage(variant)) {
    return [primary]
  }

  return [
    primary,
    [{
      label: 'Переименовать',
      icon: 'i-lucide-pencil',
      onSelect: () => openRename(variant)
    }, {
      label: variant.is_public ? 'Сделать личным' : 'Сделать общим',
      icon: variant.is_public ? 'i-lucide-lock' : 'i-lucide-globe',
      onSelect: () => toggleVisibility(variant)
    }],
    [{
      label: 'Удалить',
      icon: 'i-lucide-trash',
      color: 'error',
      onSelect: () => askDelete(variant)
    }]
  ]
}

function formatDate(value?: string | null): string {
  if (!value) {
    return '—'
  }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) {
    return '—'
  }
  return date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit', year: 'numeric' })
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Варианты (КИМ)
        </h1>
        <p class="text-sm text-muted">
          Импортируйте варианты с kompege.ru, задания из банка ФИПИ, создавайте варианты в конструкторе и назначайте группам и ученикам.
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <UButton
          label="Создать вариант"
          icon="i-lucide-plus"
          color="primary"
          @click="createOpen = true"
        />
        <UButton
          label="Импорт из ФИПИ"
          icon="i-lucide-landmark"
          color="neutral"
          variant="outline"
          @click="fipiImportOpen = true"
        />
        <UButton
          label="Импорт из JSON"
          icon="i-lucide-file-json"
          color="neutral"
          variant="outline"
          @click="jsonImportOpen = true"
        />
        <UButton
          label="Импортировать вариант"
          icon="i-lucide-download"
          color="neutral"
          variant="ghost"
          @click="importOpen = true"
        />
      </div>
    </div>

    <UTabs
      :model-value="activeScope"
      :items="tabItems"
      :content="false"
      color="primary"
      variant="pill"
      @update:model-value="value => activeScope = value as VariantScope"
    />

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
    />

    <UCard :ui="{ body: 'p-0 sm:p-0' }">
      <template #header>
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <UBadge
            :label="`Всего: ${items.length}`"
            color="neutral"
            variant="subtle"
          />
          <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
            <USelect
              v-model="subjectFilter"
              :items="subjectOptions"
              icon="i-lucide-book-marked"
              aria-label="Фильтр по предмету"
              class="w-full sm:w-52"
            />
            <UInput
              v-model="search"
              placeholder="Поиск по названию или номеру КИМ"
              icon="i-lucide-search"
              aria-label="Поиск по названию или номеру КИМ"
              class="w-full sm:w-72"
            />
          </div>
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
        v-else-if="!errorMessage && !filtered.length"
        class="p-10 text-center"
      >
        <UIcon
          name="i-lucide-file-stack"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ emptyTitle }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ emptyHint }}
        </p>
        <UButton
          v-if="!search"
          class="mt-4"
          label="Импортировать вариант"
          icon="i-lucide-download"
          color="primary"
          @click="importOpen = true"
        />
      </div>

      <UTable
        v-else-if="!errorMessage"
        v-model:sorting="sorting"
        :data="filtered"
        :columns="columns"
      >
        <template #id-cell="{ row }">
          <span class="font-mono text-sm text-toned">
            {{ row.original.id }}
          </span>
        </template>

        <template #external_kim-cell="{ row }">
          <span class="font-mono text-sm text-toned">
            {{ row.original.external_kim ?? '—' }}
          </span>
        </template>

        <template #title-cell="{ row }">
          <button
            type="button"
            class="font-medium text-highlighted text-left hover:text-primary transition-colors"
            @click="openVariant(row.original)"
          >
            {{ row.original.title }}
          </button>
          <UBadge
            v-if="!row.original.is_published"
            label="Черновик"
            color="warning"
            variant="subtle"
            size="sm"
            icon="i-lucide-file-pen-line"
            class="ml-2"
          />
        </template>

        <template #subject-cell="{ row }">
          <UBadge
            v-if="row.original.subject"
            :label="subjectName(row.original.subject, subjects)"
            color="neutral"
            variant="subtle"
          />
          <span
            v-else
            class="text-sm text-muted"
          >—</span>
        </template>

        <template #tasks-cell="{ row }">
          <UBadge
            :label="String(row.original.tasks_count)"
            color="neutral"
            variant="subtle"
          />
        </template>

        <template #author-cell="{ row }">
          <span class="text-sm text-toned">
            {{ row.original.author_username ?? '—' }}
          </span>
        </template>

        <template #created_at-cell="{ row }">
          <span class="text-sm text-muted">{{ formatDate(row.original.created_at) }}</span>
        </template>

        <template #actions-cell="{ row }">
          <div class="flex justify-end gap-1">
            <UButton
              label="Назначить"
              icon="i-lucide-send"
              color="primary"
              variant="ghost"
              size="sm"
              :disabled="!row.original.is_published"
              @click="openAssign(row.original)"
            />
            <UButton
              label="Открыть"
              icon="i-lucide-eye"
              color="neutral"
              variant="ghost"
              size="sm"
              @click="openVariant(row.original)"
            />
            <UDropdownMenu :items="menuItems(row.original)">
              <UButton
                icon="i-lucide-ellipsis-vertical"
                color="neutral"
                variant="ghost"
                size="sm"
                aria-label="Действия с вариантом"
              />
            </UDropdownMenu>
          </div>
        </template>
      </UTable>
    </UCard>

    <VariantImportModal
      v-model:open="importOpen"
      @imported="onImported"
    />

    <VariantFipiImportModal
      v-model:open="fipiImportOpen"
      @imported="onFipiImported"
    />

    <VariantJsonImportModal
      v-model:open="jsonImportOpen"
      @imported="onImported"
    />

    <VariantCreateModal
      v-model:open="createOpen"
      @created="onVariantCreated"
    />

    <AssignmentModal
      v-model:open="assignOpen"
      :initial-variant-id="assignVariantId"
    />

    <UModal
      v-model:open="renameOpen"
      title="Переименовать вариант"
      :close="!renaming"
      :dismissible="!renaming"
    >
      <template #body>
        <form
          class="space-y-4"
          @submit.prevent="confirmRename"
        >
          <UFormField
            label="Название варианта"
            name="title"
            required
          >
            <UInput
              v-model="renameValue"
              type="text"
              maxlength="255"
              placeholder="Например, Домашнее задание №5"
              :disabled="renaming"
              class="w-full"
              autofocus
            />
          </UFormField>
        </form>
      </template>

      <template #footer>
        <div class="flex items-center justify-end gap-2 w-full">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            :disabled="renaming"
            @click="renameOpen = false"
          />
          <UButton
            label="Сохранить"
            icon="i-lucide-check"
            color="primary"
            :loading="renaming"
            :disabled="!renameValue.trim()"
            @click="confirmRename"
          />
        </div>
      </template>
    </UModal>

    <ConfirmModal
      v-model:open="confirmOpen"
      :title="forceMode ? 'Удалить вместе с историей?' : 'Удалить вариант?'"
      :description="deleteDescription"
      :confirm-label="forceMode ? 'Удалить с историей' : 'Удалить'"
      confirm-color="error"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>
