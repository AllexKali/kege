<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type { TutorPackage } from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import TutorConfirmModal from '~/components/tutor/TutorConfirmModal.vue'
import TutorPackageModal from '~/components/tutor/TutorPackageModal.vue'
import { tutorMoney, tutorValidityLabel } from '~/utils/tutor'

const emit = defineEmits<{ changed: [] }>()

const api = useTutorApi()
const toast = useToast()

const items = ref<TutorPackage[]>([])
const loading = ref(false)
const errorMessage = ref('')
const modalOpen = ref(false)
const editing = ref<TutorPackage | null>(null)
const deleteOpen = ref(false)
const packageToDelete = ref<TutorPackage | null>(null)
const deleting = ref(false)
const toggling = ref<string | null>(null)

const columns: TableColumn<TutorPackage>[] = [
  { accessorKey: 'name', header: 'Название' },
  { id: 'balanceType', header: 'Тип' },
  { accessorKey: 'lessons_count', header: 'Занятий' },
  { id: 'prices', header: 'Цена' },
  { id: 'validity', header: 'Срок' },
  { accessorKey: 'duration_minutes', header: 'Длительность, мин' },
  { id: 'isActive', header: 'Статус' },
  { id: 'actions', header: '' }
]

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await api.packages(true)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить пакеты')
    items.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  modalOpen.value = true
}

function openEdit(item: TutorPackage) {
  editing.value = item
  modalOpen.value = true
}

function requestDelete(item: TutorPackage) {
  packageToDelete.value = item
  deleteOpen.value = true
}

async function confirmDelete() {
  const item = packageToDelete.value
  deleteOpen.value = false
  packageToDelete.value = null
  if (!item?.id) return
  deleting.value = true
  try {
    await api.deletePackage(item.id)
    toast.add({ title: 'Пакет удалён', color: 'success' })
    emit('changed')
    await load()
  } catch (err) {
    toast.add({ title: 'Не удалось удалить пакет', description: apiErrorMessage(err), color: 'error' })
  } finally {
    deleting.value = false
  }
}

async function toggleActive(item: TutorPackage) {
  toggling.value = item.id
  try {
    await api.updatePackage(item.id, { is_active: !item.is_active })
    item.is_active = !item.is_active
    toast.add({
      title: item.is_active ? 'Пакет включён' : 'Пакет деактивирован',
      description: item.is_active ? undefined : 'Неактивный пакет недоступен для новой оплаты.',
      color: 'success'
    })
    emit('changed')
  } catch (err) {
    toast.add({ title: 'Не удалось изменить статус пакета', description: apiErrorMessage(err), color: 'error' })
  } finally {
    toggling.value = null
  }
}

async function onSaved() {
  emit('changed')
  await load()
}

onMounted(load)
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-lg font-semibold text-highlighted">
          Пакеты занятий
        </h2>
        <UButton
          label="Создать пакет"
          icon="i-lucide-plus"
          color="primary"
          @click="openCreate"
        />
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
        name="i-lucide-package"
        class="mx-auto size-9 text-dimmed"
      />
      <p class="mt-2 font-medium text-highlighted">
        Пакетов пока нет
      </p>
      <p class="text-sm text-muted">
        Пакет — шаблон абонемента: число занятий, цена и срок действия.
      </p>
      <UButton
        label="Создать пакет"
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
      <template #balanceType-cell="{ row }">
        {{ row.original.balance_type === 'group' ? 'Групповой' : 'Индивидуальный' }}
      </template>
      <template #prices-cell="{ row }">
        <div class="whitespace-nowrap">
          <p>{{ tutorMoney(row.original.package_price) }}</p>
          <p
            v-if="row.original.balance_type === 'group' && row.original.participant_price != null"
            class="text-xs text-muted"
          >
            {{ tutorMoney(row.original.participant_price) }} / участника
          </p>
        </div>
      </template>
      <template #validity-cell="{ row }">
        {{ tutorValidityLabel(row.original) }}
      </template>
      <template #isActive-cell="{ row }">
        <UBadge
          :label="row.original.is_active ? 'Активен' : 'Неактивен'"
          :color="row.original.is_active ? 'success' : 'neutral'"
          variant="subtle"
        />
      </template>
      <template #actions-cell="{ row }">
        <div class="flex justify-end gap-1">
          <UButton
            :label="row.original.is_active ? 'Деактивировать' : 'Активировать'"
            icon="i-lucide-power"
            color="neutral"
            variant="ghost"
            size="xs"
            :loading="toggling === row.original.id"
            @click="toggleActive(row.original)"
          />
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

  <TutorPackageModal
    v-model:open="modalOpen"
    :package-item="editing"
    @saved="onSaved"
  />

  <TutorConfirmModal
    v-model:open="deleteOpen"
    title="Удалить пакет?"
    description="Существующие оплаты и остатки не изменятся. Пакет исчезнет из списка при создании новых оплат."
    :loading="deleting"
    @confirm="confirmDelete"
  />
</template>
