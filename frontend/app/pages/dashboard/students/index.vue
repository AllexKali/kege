<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { GroupResponse, StudentCredentials } from '~/types/api'
import { sortableHeader } from '~/utils/table'

definePageMeta({ title: 'Ученики', roles: ['teacher', 'admin'] })

const api = useUsersApi()
const groupsApi = useGroupsApi()
const { copy } = useCopyToClipboard()
const toast = useToast()

const students = ref<StudentCredentials[]>([])
const groups = ref<GroupResponse[]>([])
const cardOpen = ref(false)
const loading = ref(false)
const errorMessage = ref('')

const search = ref('')
const groupFilter = ref('all')
// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'username', desc: false }])

const createOpen = ref(false)
const bulkOpen = ref(false)
const passwordOpen = ref(false)
const addGroupOpen = ref(false)
const profileOpen = ref(false)
const resultOpen = ref(false)
const blockOpen = ref(false)
const deleteOpen = ref(false)

const resultItems = ref<{ username: string, password: string | null }[]>([])
const selected = ref<StudentCredentials | null>(null)
const busyId = ref<string | null>(null)
const actionLoading = ref(false)

const columns: TableColumn<StudentCredentials>[] = [
  { accessorKey: 'username', header: sortableHeader('Логин'), enableSorting: true },
  { id: 'category', header: sortableHeader('Кабинет'), enableSorting: true, accessorFn: row => categoryLabel(row.category) },
  { id: 'password', header: 'Пароль' },
  { id: 'status', header: sortableHeader('Статус'), enableSorting: true, accessorFn: row => (row.is_active ? 'Активен' : 'Заблокирован') },
  { id: 'actions', header: '' }
]

const groupItems = computed(() => [
  { label: 'Все группы', value: 'all' },
  ...groups.value.map(group => ({ label: group.name, value: String(group.id) }))
])

function categoryLabel(category: StudentCredentials['category']) {
  return category === 'private' ? 'Частный ученик' : 'Мой студент'
}

function paymentLabel(paymentType: StudentCredentials['payment_type']) {
  if (paymentType === 'per_lesson') {
    return 'за занятие'
  }
  if (paymentType === 'subscription') {
    return 'абонемент'
  }
  if (paymentType === 'private_group') {
    return 'группа'
  }
  return ''
}

async function loadStudents(silent = false) {
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    const params: { group_id?: number, search?: string } = {}
    if (groupFilter.value !== 'all') {
      params.group_id = Number(groupFilter.value)
    }
    const term = search.value.trim()
    if (term) {
      params.search = term
    }
    const res = await api.credentials(params)
    students.value = res.items
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить учеников')
  } finally {
    loading.value = false
  }
}

async function loadGroups() {
  try {
    groups.value = await groupsApi.list()
  } catch {
    groups.value = []
  }
}

onMounted(() => {
  loadGroups()
  loadStudents()
})

let searchTimer: ReturnType<typeof setTimeout> | undefined
watch([search, groupFilter], () => {
  if (searchTimer) {
    clearTimeout(searchTimer)
  }
  searchTimer = setTimeout(() => loadStudents(true), 300)
})

function onCreated(items: { username: string, password: string | null }[]) {
  resultItems.value = items
  resultOpen.value = true
  loadStudents(true)
}

function openResetPassword(student: StudentCredentials) {
  selected.value = student
  passwordOpen.value = true
}

function openAddGroup(student: StudentCredentials) {
  selected.value = student
  addGroupOpen.value = true
}

// Карточка успеваемости ученика (ТЗ, раздел 12).
function openCard(student: StudentCredentials) {
  selected.value = student
  cardOpen.value = true
}

function openProfile(student: StudentCredentials) {
  selected.value = student
  profileOpen.value = true
}

function askBlock(student: StudentCredentials) {
  selected.value = student
  blockOpen.value = true
}

function askDelete(student: StudentCredentials) {
  selected.value = student
  deleteOpen.value = true
}

function menuItems(student: StudentCredentials): DropdownMenuItem[][] {
  return [
    [{
      label: 'Профиль ученика',
      icon: 'i-lucide-contact-round',
      onSelect: () => openProfile(student)
    }, {
      label: 'Сбросить пароль',
      icon: 'i-lucide-key-round',
      onSelect: () => openResetPassword(student)
    }, {
      label: 'Добавить в группу',
      icon: 'i-lucide-users-round',
      onSelect: () => openAddGroup(student)
    }, {
      label: 'Успеваемость',
      icon: 'i-lucide-chart-line',
      onSelect: () => openCard(student)
    }],
    [{
      label: student.is_active ? 'Заблокировать' : 'Разблокировать',
      icon: student.is_active ? 'i-lucide-ban' : 'i-lucide-circle-check',
      onSelect: () => (student.is_active ? askBlock(student) : toggleActive(student))
    }],
    [{
      label: 'Удалить',
      icon: 'i-lucide-trash',
      color: 'error',
      onSelect: () => askDelete(student)
    }]
  ]
}

async function toggleActive(student: StudentCredentials) {
  busyId.value = student.id
  try {
    await api.update(student.id, { is_active: !student.is_active })
    toast.add({
      title: student.is_active ? `«${student.username}» заблокирован` : `«${student.username}» разблокирован`,
      color: 'success'
    })
    await loadStudents(true)
  } catch (err) {
    toast.add({ title: 'Не удалось изменить статус', description: apiErrorMessage(err), color: 'error' })
  } finally {
    busyId.value = null
  }
}

async function confirmBlock() {
  if (!selected.value) {
    return
  }
  actionLoading.value = true
  try {
    await api.update(selected.value.id, { is_active: false })
    toast.add({ title: `«${selected.value.username}» заблокирован`, color: 'success' })
    blockOpen.value = false
    await loadStudents(true)
  } catch (err) {
    toast.add({ title: 'Не удалось заблокировать', description: apiErrorMessage(err), color: 'error' })
  } finally {
    actionLoading.value = false
  }
}

async function confirmDelete() {
  if (!selected.value) {
    return
  }
  actionLoading.value = true
  try {
    const res = await api.remove(selected.value.id)
    if (res.deleted) {
      toast.add({ title: `Ученик «${selected.value.username}» удалён`, color: 'success' })
    } else {
      toast.add({
        title: 'Аккаунт заблокирован, а не удалён',
        description: 'У ученика есть история попыток, поэтому он переведён в архив.',
        color: 'warning'
      })
    }
    deleteOpen.value = false
    await loadStudents(true)
  } catch (err) {
    toast.add({
      title: 'Не удалось удалить ученика',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    actionLoading.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Ученики
        </h1>
        <p class="text-sm text-muted">
          Аккаунты учеников. Пароли не хранятся в открытом виде — при создании или сбросе пароль показывается один раз.
        </p>
      </div>

      <div class="flex items-center gap-2">
        <UButton
          label="Массово"
          icon="i-lucide-users"
          color="neutral"
          variant="subtle"
          @click="bulkOpen = true"
        />
        <UButton
          label="Добавить ученика"
          icon="i-lucide-user-plus"
          color="primary"
          @click="createOpen = true"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => loadStudents() }]"
    />

    <UCard :ui="{ body: 'p-0 sm:p-0' }">
      <template #header>
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div class="flex items-center gap-2">
            <UBadge
              :label="`Всего: ${students.length}`"
              color="neutral"
              variant="subtle"
            />
          </div>
          <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
            <USelect
              v-model="groupFilter"
              :items="groupItems"
              icon="i-lucide-users-round"
              aria-label="Фильтр по группе"
              class="w-full sm:w-52"
            />
            <UInput
              v-model="search"
              placeholder="Поиск по логину"
              icon="i-lucide-search"
              aria-label="Поиск по логину"
              class="w-full sm:w-60"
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
        v-else-if="!errorMessage && !students.length"
        class="p-10 text-center"
      >
        <UIcon
          name="i-lucide-user-search"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ search || groupFilter !== 'all' ? 'Ничего не найдено' : 'Учеников пока нет' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ search || groupFilter !== 'all'
            ? 'Измените условия поиска или выберите другую группу.'
            : 'Создайте первого ученика — логин и пароль можно выдать сразу.' }}
        </p>
        <UButton
          v-if="!search && groupFilter === 'all'"
          class="mt-4"
          label="Добавить ученика"
          icon="i-lucide-user-plus"
          color="primary"
          @click="createOpen = true"
        />
      </div>

      <UTable
        v-else-if="!errorMessage"
        v-model:sorting="sorting"
        :data="students"
        :columns="columns"
      >
        <template #username-cell="{ row }">
          <div class="flex items-center gap-2">
            <UAvatar
              :alt="row.original.username"
              size="xs"
            />
            <span class="font-medium text-highlighted">{{ row.original.username }}</span>
            <UButton
              icon="i-lucide-copy"
              color="neutral"
              variant="ghost"
              size="xs"
              aria-label="Скопировать логин"
              @click="copy(row.original.username, 'Логин скопирован')"
            />
          </div>
        </template>

        <template #category-cell="{ row }">
          <div class="flex flex-col items-start gap-1">
            <UBadge
              :label="categoryLabel(row.original.category)"
              :color="row.original.category === 'private' ? 'warning' : 'neutral'"
              variant="subtle"
              size="sm"
            />
            <span
              v-if="row.original.category === 'private' && row.original.payment_type"
              class="text-xs text-muted"
            >
              {{ paymentLabel(row.original.payment_type) }}
            </span>
            <span
              v-else-if="row.original.source_name"
              class="text-xs text-muted"
            >
              {{ row.original.source_name }}
            </span>
          </div>
        </template>

        <template #password-cell="{ row }">
          <div class="flex items-center gap-2">
            <UBadge
              v-if="row.original.must_change_password"
              label="Не изменён"
              color="warning"
              variant="subtle"
              size="sm"
            />
            <UBadge
              v-else
              label="Сменён учеником"
              color="neutral"
              variant="subtle"
              size="sm"
            />
            <UButton
              label="Сбросить"
              icon="i-lucide-key-round"
              color="neutral"
              variant="ghost"
              size="xs"
              @click="openResetPassword(row.original)"
            />
          </div>
        </template>

        <template #status-cell="{ row }">
          <UBadge
            :label="row.original.is_active ? 'Активен' : 'Заблокирован'"
            :color="row.original.is_active ? 'success' : 'error'"
            variant="subtle"
          />
        </template>

        <template #actions-cell="{ row }">
          <div class="flex justify-end">
            <UDropdownMenu :items="menuItems(row.original)">
              <UButton
                icon="i-lucide-ellipsis-vertical"
                color="neutral"
                variant="ghost"
                size="sm"
                :loading="busyId === row.original.id"
                aria-label="Действия"
              />
            </UDropdownMenu>
          </div>
        </template>
      </UTable>
    </UCard>

    <StudentCreateModal
      v-model:open="createOpen"
      :groups="groups"
      @created="onCreated"
    />

    <StudentBulkCreateModal
      v-model:open="bulkOpen"
      :groups="groups"
      @created="onCreated"
    />

    <StudentPasswordModal
      v-model:open="passwordOpen"
      :student="selected"
      @saved="onCreated"
    />

    <AddStudentToGroupModal
      v-model:open="addGroupOpen"
      :student="selected"
      :groups="groups"
      @added="loadStudents(true)"
    />

    <CredentialsResultModal
      v-model:open="resultOpen"
      :items="resultItems"
    />

    <StudentAnalyticsModal
      v-model:open="cardOpen"
      :student-id="selected?.id ?? null"
      :username="selected?.username ?? null"
    />

    <StudentProfileModal
      v-model:open="profileOpen"
      :student="selected"
      :groups="groups"
      @saved="loadStudents(true)"
    />

    <ConfirmModal
      v-model:open="blockOpen"
      title="Заблокировать ученика?"
      :description="selected
        ? `«${selected.username}» не сможет войти в систему, но история сохранится.`
        : undefined"
      confirm-label="Заблокировать"
      confirm-color="warning"
      :loading="actionLoading"
      @confirm="confirmBlock"
    />

    <ConfirmModal
      v-model:open="deleteOpen"
      title="Удалить ученика?"
      :description="selected
        ? `Аккаунт «${selected.username}» будет удалён. Если у ученика есть история попыток, он будет переведён в архив (заблокирован).`
        : undefined"
      confirm-label="Удалить"
      confirm-color="error"
      :loading="actionLoading"
      @confirm="confirmDelete"
    />
  </div>
</template>
