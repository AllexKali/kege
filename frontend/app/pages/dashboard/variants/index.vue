<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { VariantResponse } from '~/types/api'

definePageMeta({ title: 'Варианты (КИМ)', roles: ['teacher', 'admin'] })

const api = useVariantsApi()
const router = useRouter()
const toast = useToast()

const items = ref<VariantResponse[]>([])
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')

const importOpen = ref(false)
const confirmOpen = ref(false)
const forceMode = ref(false)
const conflictMessage = ref('')
const deleting = ref(false)
const selected = ref<VariantResponse | null>(null)

const columns: TableColumn<VariantResponse>[] = [
  { accessorKey: 'external_kim', header: 'КИМ', enableSorting: true },
  { accessorKey: 'title', header: 'Название', enableSorting: true },
  { id: 'tasks', header: 'Заданий' },
  { id: 'visibility', header: 'Доступ' },
  { accessorKey: 'created_at', header: 'Импортирован', enableSorting: true },
  { id: 'actions', header: '' }
]

// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'created_at', desc: true }])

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
    items.value = await api.list()
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить варианты')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function onImported() {
  load()
}

function openVariant(variant: VariantResponse) {
  router.push(`/dashboard/variants/${variant.id}`)
}

function askDelete(variant: VariantResponse) {
  selected.value = variant
  forceMode.value = false
  conflictMessage.value = ''
  confirmOpen.value = true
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

function menuItems(variant: VariantResponse): DropdownMenuItem[][] {
  return [
    [{
      label: 'Открыть',
      icon: 'i-lucide-eye',
      onSelect: () => openVariant(variant)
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
          Импортируйте варианты с kompege.ru по номеру и назначайте их группам и ученикам.
        </p>
      </div>

      <UButton
        label="Импортировать вариант"
        icon="i-lucide-download"
        color="primary"
        @click="importOpen = true"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
    />

    <UCard :ui="{ body: 'p-0 sm:p-0' }">
      <template #header>
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <UBadge
            :label="`Всего: ${items.length}`"
            color="neutral"
            variant="subtle"
          />
          <UInput
            v-model="search"
            placeholder="Поиск по названию или номеру КИМ"
            icon="i-lucide-search"
            class="w-full sm:w-72"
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
        v-else-if="!filtered.length"
        class="p-10 text-center"
      >
        <UIcon
          name="i-lucide-file-stack"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ search ? 'Ничего не найдено' : 'Вариантов пока нет' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ search
            ? 'Измените поисковый запрос.'
            : 'Импортируйте первый вариант по номеру КИМ с kompege.ru.' }}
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
        v-else
        v-model:sorting="sorting"
        :data="filtered"
        :columns="columns"
      >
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
        </template>

        <template #tasks-cell="{ row }">
          <UBadge
            :label="String(row.original.tasks_count)"
            color="neutral"
            variant="subtle"
          />
        </template>

        <template #visibility-cell="{ row }">
          <UBadge
            :label="row.original.is_public ? 'Общий' : 'Личный'"
            :color="row.original.is_public ? 'success' : 'neutral'"
            variant="subtle"
          />
        </template>

        <template #created-cell="{ row }">
          <span class="text-sm text-muted">{{ formatDate(row.original.created_at) }}</span>
        </template>

        <template #actions-cell="{ row }">
          <div class="flex justify-end gap-1">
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
