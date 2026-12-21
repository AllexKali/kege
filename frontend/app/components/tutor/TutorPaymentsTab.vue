<script setup lang="ts">
import type { TableColumn } from '@nuxt/ui'
import type {
  GroupResponse,
  TutorPackage,
  TutorPayment,
  TutorPaymentsFilters
} from '~/types/api'

import { useTutorBalances, useTutorApi } from '~/composables/useTutorApi'
import TutorConfirmModal from '~/components/tutor/TutorConfirmModal.vue'
import TutorPaymentModal from '~/components/tutor/TutorPaymentModal.vue'
import {
  isTutorPaymentExpired,
  tutorBalanceLabel,
  tutorMoney,
  tutorTargetFromKey,
  tutorTargetKey,
  tutorTargetLabel
} from '~/utils/tutor'

const props = defineProps<{
  filters: TutorPaymentsFilters
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  packages: TutorPackage[]
  initialStudentId?: string
  initialGroupId?: number | null
  autoCreate?: boolean
}>()

const emit = defineEmits<{
  'update:filters': [value: TutorPaymentsFilters]
  'changed': []
  'create': []
}>()

const api = useTutorApi()
const balances = useTutorBalances()
const toast = useToast()

const items = ref<TutorPayment[]>([])
const loading = ref(false)
const errorMessage = ref('')
const modalOpen = ref(false)
const editing = ref<TutorPayment | null>(null)
const deleting = ref(false)
const deleteOpen = ref(false)
const paymentToDelete = ref<TutorPayment | null>(null)

const columns: TableColumn<TutorPayment>[] = [
  { accessorKey: 'paid_at', header: 'Дата' },
  { id: 'target', header: 'Ученик / группа' },
  { id: 'package', header: 'Пакет' },
  { accessorKey: 'lessons_count', header: 'Оплачено занятий' },
  { id: 'amount', header: 'Сумма, ₽' },
  { id: 'valid_until', header: 'Срок действия' },
  { id: 'balance', header: 'Остаток цели' },
  { accessorKey: 'comment', header: 'Комментарий' },
  { id: 'actions', header: '' }
]

const goalOptions = computed(() => [
  { label: 'Все цели', value: 'all' },
  ...props.students.map(student => ({ label: student.username, value: `student:${student.id}` })),
  ...props.groups.map(group => ({ label: `Группа: ${group.name}`, value: `group:${group.id}` }))
])

const hasFilters = computed(() => Boolean(
  props.filters.dateFrom || props.filters.dateTo || props.filters.studentId || props.filters.groupId != null
))
const hasExpired = computed(() => items.value.some(item =>
  isTutorPaymentExpired(item.valid_until) || item.is_expired === true
))

function patch(value: Partial<TutorPaymentsFilters>) {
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

function expired(item: TutorPayment): boolean {
  return item.is_expired === true || isTutorPaymentExpired(item.valid_until)
}

function balanceLabel(item: TutorPayment) {
  return tutorBalanceLabel(balances.get(item.student_id ? 'student' : 'group', item.student_id ?? item.group_id))
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    items.value = await api.payments(props.filters)
    await balances.loadTargets(
      items.value.map(item => item.student_id).filter((id): id is string => Boolean(id)),
      items.value.map(item => item.group_id).filter((id): id is number => id != null)
    )
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить оплаты')
    items.value = []
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  modalOpen.value = true
}

function openEdit(item: TutorPayment) {
  editing.value = item
  modalOpen.value = true
}

function requestDelete(item: TutorPayment) {
  paymentToDelete.value = item
  deleteOpen.value = true
}

async function confirmDelete() {
  const item = paymentToDelete.value
  deleteOpen.value = false
  paymentToDelete.value = null
  if (!item?.id) return
  deleting.value = true
  try {
    await api.deletePayment(item.id)
    toast.add({ title: 'Оплата удалена. Остаток пересчитан', color: 'success' })
    if (item.student_id) await balances.refresh('student', item.student_id)
    if (item.group_id != null) await balances.refresh('group', item.group_id)
    emit('changed')
    await load()
  } catch (err) {
    toast.add({ title: 'Не удалось удалить оплату', description: apiErrorMessage(err), color: 'error' })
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
          Оплаты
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
              class="w-52"
            />
          </UFormField>
          <UButton
            v-if="hasFilters"
            label="Сбросить фильтры"
            icon="i-lucide-x"
            color="neutral"
            variant="ghost"
            @click="patch({ dateFrom: '', dateTo: '', studentId: '', groupId: null })"
          />
          <UButton
            label="Добавить оплату"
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
    <UAlert
      v-else-if="hasExpired"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      title="Срок оплаты истёк"
      description="Проверьте настройку поведения для истёкших оплат в разделе «Настройки»."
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
        name="i-lucide-wallet"
        class="mx-auto size-9 text-dimmed"
      />
      <p class="mt-2 font-medium text-highlighted">
        {{ hasFilters ? 'Нет оплат по выбранным фильтрам' : 'Оплат пока нет' }}
      </p>
      <UButton
        v-if="!hasFilters"
        label="Добавить оплату"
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
      <template #paid_at-cell="{ row }">
        {{ row.original.paid_at?.slice(0, 10) }}
      </template>
      <template #target-cell="{ row }">
        {{ tutorTargetLabel(row.original) }}
      </template>
      <template #package-cell="{ row }">
        <span v-if="row.original.package_id">
          {{ row.original.package_name || `Пакет №${row.original.package_id}` }}
        </span>
        <span
          v-else
          class="text-muted"
        >Вручную</span>
      </template>
      <template #amount-cell="{ row }">
        {{ tutorMoney(row.original.amount) }}
      </template>
      <template #valid_until-cell="{ row }">
        <div class="flex flex-wrap items-center gap-2">
          <span>{{ row.original.valid_until?.slice(0, 10) || 'Бессрочно' }}</span>
          <UBadge
            v-if="expired(row.original)"
            label="Истёк"
            color="warning"
            variant="subtle"
            size="xs"
          />
        </div>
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

  <TutorPaymentModal
    v-model:open="modalOpen"
    :payment="editing"
    :students="props.students"
    :groups="props.groups"
    :packages="props.packages"
    :initial-student-id="props.initialStudentId"
    :initial-group-id="props.initialGroupId"
    @saved="onSaved"
  />

  <TutorConfirmModal
    v-model:open="deleteOpen"
    title="Удалить оплату?"
    description="Баланс цели будет пересчитан."
    :loading="deleting"
    @confirm="confirmDelete"
  />
</template>
