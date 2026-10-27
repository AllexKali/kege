<script setup lang="ts">
import type { DropdownMenuItem, TableColumn } from '@nuxt/ui'
import type { RoleName, Subject, UserResponse } from '~/types/api'
import { sortableHeader } from '~/utils/table'

definePageMeta({ title: 'Пользователи', roles: ['admin'] })

const api = useUsersApi()
const subjectsApi = useSubjectsApi()
const auth = useAuth()
const { copy } = useCopyToClipboard()
const toast = useToast()

const users = ref<UserResponse[]>([])
const subjectCatalog = ref<Subject[]>([])
const total = ref(0)
const loading = ref(false)
const errorMessage = ref('')

const search = ref('')
const roleFilter = ref<'all' | RoleName>('all')
const page = ref(1)
const pageSize = 20

// Сортировка управляется таблицей (TanStack): { id: колонка, desc }.
const sorting = ref<{ id: string, desc: boolean }[]>([{ id: 'username', desc: false }])

const createOpen = ref(false)
const roleOpen = ref(false)
const passwordOpen = ref(false)
const usernameOpen = ref(false)
const resultOpen = ref(false)
const blockOpen = ref(false)
const deleteOpen = ref(false)
const subjectsOpen = ref(false)

const resultItems = ref<{ username: string, password: string | null }[]>([])
const selected = ref<UserResponse | null>(null)
const busyId = ref<string | null>(null)
const actionLoading = ref(false)

const currentUserId = computed(() => auth.user.value?.id ?? null)

const columns: TableColumn<UserResponse>[] = [
  { accessorKey: 'username', header: sortableHeader('Логин'), enableSorting: true },
  { id: 'roles', header: 'Роли' },
  { id: 'subjects', header: 'Предметы' },
  { id: 'status', header: sortableHeader('Статус'), enableSorting: true, accessorFn: row => (row.is_active ? 'Активен' : 'Заблокирован') },
  { id: 'created_at', header: sortableHeader('Создан'), enableSorting: true, accessorFn: row => new Date(row.created_at).getTime() },
  { id: 'actions', header: '' }
]

const roleItems = computed(() => [
  { label: 'Все роли', value: 'all' },
  { label: 'Ученик', value: 'student' },
  { label: 'Учитель', value: 'teacher' },
  { label: 'Админ', value: 'admin' }
])

function formatDate(value: string) {
  return new Date(value).toLocaleDateString('ru-RU')
}

function isSelf(user: UserResponse) {
  return user.id === currentUserId.value
}

function isTeacher(user: UserResponse) {
  return user.roles.some(role => role.name === 'teacher')
}

/** Справочник предметов для человекочитаемых названий (не критичен для страницы). */
async function loadSubjectCatalog() {
  try {
    subjectCatalog.value = await subjectsApi.list()
  } catch {
    subjectCatalog.value = []
  }
}

async function loadUsers(silent = false) {
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    const params: { role?: RoleName, search?: string, limit: number, offset: number } = {
      limit: pageSize,
      offset: (page.value - 1) * pageSize
    }
    if (roleFilter.value !== 'all') {
      params.role = roleFilter.value
    }
    const term = search.value.trim()
    if (term) {
      params.search = term
    }
    const res = await api.list(params)
    users.value = res.items
    total.value = res.total
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить пользователей')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadUsers()
  loadSubjectCatalog()
})

let searchTimer: ReturnType<typeof setTimeout> | undefined
watch([search, roleFilter], () => {
  if (searchTimer) {
    clearTimeout(searchTimer)
  }
  searchTimer = setTimeout(() => {
    page.value = 1
    loadUsers(true)
  }, 300)
})

watch(page, () => loadUsers())

function onCreated(items: { username: string, password: string | null }[]) {
  resultItems.value = items
  resultOpen.value = true
  page.value = 1
  loadUsers(true)
}

function openRole(user: UserResponse) {
  selected.value = user
  roleOpen.value = true
}

function openResetPassword(user: UserResponse) {
  selected.value = user
  passwordOpen.value = true
}

function openSubjects(user: UserResponse) {
  selected.value = user
  subjectsOpen.value = true
}

function openUsername(user: UserResponse) {
  selected.value = user
  usernameOpen.value = true
}

function askBlock(user: UserResponse) {
  selected.value = user
  blockOpen.value = true
}

function askDelete(user: UserResponse) {
  selected.value = user
  deleteOpen.value = true
}

function menuItems(user: UserResponse): DropdownMenuItem[][] {
  const groups: DropdownMenuItem[][] = [
    [
      ...(isTeacher(user)
        ? [{
            label: 'Предметы',
            icon: 'i-lucide-book-marked',
            onSelect: () => openSubjects(user)
          }]
        : []),
      {
        label: 'Изменить логин',
        icon: 'i-lucide-pencil',
        onSelect: () => openUsername(user)
      },
      {
        label: 'Сменить роль',
        icon: 'i-lucide-shield',
        onSelect: () => openRole(user)
      },
      {
        label: 'Сбросить пароль',
        icon: 'i-lucide-key-round',
        onSelect: () => openResetPassword(user)
      }
    ]
  ]

  if (!isSelf(user)) {
    groups.push([
      {
        label: user.is_active ? 'Заблокировать' : 'Разблокировать',
        icon: user.is_active ? 'i-lucide-ban' : 'i-lucide-circle-check',
        onSelect: () => (user.is_active ? askBlock(user) : toggleActive(user))
      }
    ])
    groups.push([
      {
        label: 'Удалить',
        icon: 'i-lucide-trash',
        color: 'error',
        onSelect: () => askDelete(user)
      }
    ])
  }

  return groups
}

async function toggleActive(user: UserResponse) {
  busyId.value = user.id
  try {
    await api.update(user.id, { is_active: !user.is_active })
    toast.add({
      title: user.is_active ? `«${user.username}» заблокирован` : `«${user.username}» разблокирован`,
      color: 'success'
    })
    await loadUsers(true)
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
    await loadUsers(true)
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
      toast.add({ title: `Пользователь «${selected.value.username}» удалён`, color: 'success' })
    } else {
      toast.add({
        title: 'Аккаунт заблокирован, а не удалён',
        description: 'У пользователя есть история (группы, назначения или попытки), поэтому он переведён в архив.',
        color: 'warning'
      })
    }
    deleteOpen.value = false
    await loadUsers(true)
  } catch (err) {
    toast.add({ title: 'Не удалось удалить пользователя', description: apiErrorMessage(err), color: 'error' })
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
          Пользователи
        </h1>
        <p class="text-sm text-muted">
          Управление учителями и администраторами (зона супер-администратора).
        </p>
      </div>

      <UButton
        label="Добавить пользователя"
        icon="i-lucide-user-plus"
        color="primary"
        @click="createOpen = true"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => loadUsers() }]"
    />

    <UCard :ui="{ body: 'p-0 sm:p-0' }">
      <template #header>
        <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <UBadge
            :label="`Всего: ${total}`"
            color="neutral"
            variant="subtle"
          />
          <div class="flex flex-col gap-2 sm:flex-row sm:items-center">
            <USelect
              v-model="roleFilter"
              :items="roleItems"
              icon="i-lucide-shield"
              aria-label="Фильтр по роли"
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
        v-else-if="!errorMessage && !users.length"
        class="p-10 text-center"
      >
        <UIcon
          name="i-lucide-user-search"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          {{ search || roleFilter !== 'all' ? 'Ничего не найдено' : 'Пользователей пока нет' }}
        </p>
        <p class="text-sm text-muted mt-1">
          {{ search || roleFilter !== 'all'
            ? 'Измените условия поиска или выберите другую роль.'
            : 'Создайте первого пользователя.' }}
        </p>
      </div>

      <UTable
        v-else-if="!errorMessage"
        v-model:sorting="sorting"
        :data="users"
        :columns="columns"
      >
        <template #username-cell="{ row }">
          <div class="flex items-center gap-2">
            <UAvatar
              :alt="row.original.username"
              size="xs"
            />
            <span class="font-medium text-highlighted">{{ row.original.username }}</span>
            <UBadge
              v-if="isSelf(row.original)"
              label="вы"
              color="primary"
              variant="subtle"
              size="sm"
            />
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

        <template #roles-cell="{ row }">
          <div class="flex flex-wrap gap-1">
            <UBadge
              v-for="role in row.original.roles"
              :key="role.id"
              :label="roleLabel(role.name)"
              color="primary"
              variant="subtle"
            />
          </div>
        </template>

        <template #subjects-cell="{ row }">
          <div
            v-if="isTeacher(row.original) && row.original.subjects?.length"
            class="flex flex-wrap gap-1"
          >
            <UBadge
              v-for="code in row.original.subjects"
              :key="code"
              :label="subjectName(code, subjectCatalog)"
              color="neutral"
              variant="subtle"
            />
          </div>
          <span
            v-else
            class="text-sm text-muted"
          >—</span>
        </template>

        <template #status-cell="{ row }">
          <UBadge
            :label="row.original.is_active ? 'Активен' : 'Заблокирован'"
            :color="row.original.is_active ? 'success' : 'error'"
            variant="subtle"
          />
        </template>

        <template #created_at-cell="{ row }">
          <span class="text-sm text-toned">{{ formatDate(row.original.created_at) }}</span>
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

      <template
        v-if="!loading && total > pageSize"
        #footer
      >
        <div class="flex justify-center">
          <UPagination
            v-model:page="page"
            :total="total"
            :items-per-page="pageSize"
          />
        </div>
      </template>
    </UCard>

    <UserCreateModal
      v-model:open="createOpen"
      @created="onCreated"
    />

    <TeacherSubjectsModal
      v-model:open="subjectsOpen"
      :user="selected"
      @saved="loadUsers(true)"
    />

    <UserUsernameModal
      v-model:open="usernameOpen"
      :user="selected"
      @saved="loadUsers(true)"
    />

    <UserRoleModal
      v-model:open="roleOpen"
      :user="selected"
      @saved="loadUsers(true)"
    />

    <UserPasswordModal
      v-model:open="passwordOpen"
      :user="selected"
      @saved="onCreated"
    />

    <CredentialsResultModal
      v-model:open="resultOpen"
      :items="resultItems"
    />

    <ConfirmModal
      v-model:open="blockOpen"
      title="Заблокировать пользователя?"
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
      title="Удалить пользователя?"
      :description="selected
        ? `Аккаунт «${selected.username}» будет удалён. Если у пользователя есть история, он будет переведён в архив (заблокирован).`
        : undefined"
      confirm-label="Удалить"
      confirm-color="error"
      :loading="actionLoading"
      @confirm="confirmDelete"
    />
  </div>
</template>
