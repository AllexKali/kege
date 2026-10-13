<script setup lang="ts">
import type { DropdownMenuItem } from '@nuxt/ui'
import type { GroupResponse } from '~/types/api'

definePageMeta({ title: 'Группы' })

const auth = useAuth()
const api = useGroupsApi()
const { copy } = useCopyToClipboard()
const toast = useToast()

const groups = ref<GroupResponse[]>([])
const counts = ref<Record<number, number>>({})
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')

const formOpen = ref(false)
const membersOpen = ref(false)
const joinOpen = ref(false)
const confirmOpen = ref(false)
const editingGroup = ref<GroupResponse | null>(null)
const activeGroupId = ref<number | null>(null)
const groupToDelete = ref<GroupResponse | null>(null)
const deleting = ref(false)

// Массовое создание учеников прямо из карточки группы.
const bulkOpen = ref(false)
const bulkGroupId = ref<number | undefined>(undefined)
const resultOpen = ref(false)
const resultItems = ref<{ username: string, password: string | null }[]>([])

const isTeacher = computed(() => auth.isTeacher.value)

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const list = await api.list()
    groups.value = list
    if (isTeacher.value) {
      const details = await Promise.all(list.map(group => api.get(group.id).catch(() => null)))
      const map: Record<number, number> = {}
      details.forEach((detail, index) => {
        const group = list[index]
        if (detail && group) {
          map[group.id] = detail.students.length
        }
      })
      counts.value = map
    } else {
      // Ученикам состав группы недоступен — счётчики не запрашиваем.
      counts.value = {}
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить группы')
  } finally {
    loading.value = false
  }
}

const filteredGroups = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return groups.value
  }
  return groups.value.filter(group => group.name.toLowerCase().includes(term))
})

const sortedGroups = computed(() => {
  const result = [...filteredGroups.value]
  result.sort((a, b) => a.name.localeCompare(b.name))
  return result
})

onMounted(load)

function countLabel(groupId: number): string {
  const count = counts.value[groupId]
  if (count === undefined) {
    return 'участники'
  }
  return `${count} ${plural(count, 'ученик', 'ученика', 'учеников')}`
}

function openCreate() {
  editingGroup.value = null
  formOpen.value = true
}

function openRename(group: GroupResponse) {
  editingGroup.value = group
  formOpen.value = true
}

function openMembers(group: GroupResponse) {
  activeGroupId.value = group.id
  membersOpen.value = true
}

function openBulkCreate() {
  bulkGroupId.value = activeGroupId.value ?? undefined
  membersOpen.value = false
  bulkOpen.value = true
}

function onBulkCreated(items: { username: string, password: string | null }[]) {
  resultItems.value = items
  resultOpen.value = true
  load()
}

function askDelete(group: GroupResponse) {
  groupToDelete.value = group
  confirmOpen.value = true
}

async function confirmDelete() {
  if (!groupToDelete.value) {
    return
  }
  deleting.value = true
  try {
    const res = await api.remove(groupToDelete.value.id)
    toast.add({ title: res.message, color: 'success' })
    confirmOpen.value = false
    groupToDelete.value = null
    await load()
  } catch (err) {
    toast.add({
      title: 'Не удалось удалить группу',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    deleting.value = false
  }
}

function menuItems(group: GroupResponse): DropdownMenuItem[][] {
  return [
    [{
      label: 'Состав группы',
      icon: 'i-lucide-users',
      onSelect: () => openMembers(group)
    }, {
      label: 'Переименовать',
      icon: 'i-lucide-pencil',
      onSelect: () => openRename(group)
    }],
    [{
      label: 'Удалить',
      icon: 'i-lucide-trash',
      color: 'error',
      onSelect: () => askDelete(group)
    }]
  ]
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          {{ isTeacher ? 'Учебные группы' : 'Мои группы' }}
        </h1>
        <p class="text-sm text-muted">
          {{ isTeacher
            ? 'Создавайте группы, приглашайте учеников по коду и управляйте составом.'
            : 'Группы, в которых вы состоите, и вступление по инвайт-коду.' }}
        </p>
      </div>

      <div class="flex items-center gap-2">
        <UInput
          v-model="search"
          placeholder="Поиск по названию группы"
          icon="i-lucide-search"
          aria-label="Поиск по названию группы"
          class="w-full sm:w-64"
        />
        <UButton
          v-if="isTeacher"
          label="Создать группу"
          icon="i-lucide-plus"
          color="primary"
          @click="openCreate"
        />
        <UButton
          v-else
          label="Вступить по коду"
          icon="i-lucide-ticket"
          color="primary"
          @click="joinOpen = true"
        />
      </div>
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

    <div
      v-else-if="!errorMessage && !filteredGroups.length"
      class="rounded-xl border border-dashed border-default p-10 text-center"
    >
      <UIcon
        name="i-lucide-users-round"
        class="size-10 text-muted mx-auto mb-3"
      />
      <p class="font-medium text-highlighted">
        {{ search ? 'Ничего не найдено' : (isTeacher ? 'У вас пока нет групп' : 'Вы пока не состоите ни в одной группе') }}
      </p>
      <p class="text-sm text-muted mt-1">
        {{ search
          ? 'Измените поисковый запрос.'
          : (isTeacher
            ? 'Создайте первую группу, чтобы начать работу.'
            : 'Введите инвайт-код, который дал преподаватель.') }}
      </p>
      <UButton
        v-if="!search"
        class="mt-4"
        :label="isTeacher ? 'Создать группу' : 'Вступить по коду'"
        :icon="isTeacher ? 'i-lucide-plus' : 'i-lucide-ticket'"
        color="primary"
        @click="isTeacher ? openCreate() : (joinOpen = true)"
      />
    </div>

    <div
      v-else-if="!errorMessage"
      class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3"
    >
      <UCard
        v-for="group in sortedGroups"
        :key="group.id"
        class="flex flex-col"
      >
        <div class="flex items-start justify-between gap-3">
          <div class="min-w-0">
            <h3 class="font-semibold text-highlighted truncate">
              {{ group.name }}
            </h3>
            <p
              v-if="isTeacher"
              class="text-sm text-muted"
            >
              {{ countLabel(group.id) }}
            </p>
          </div>

          <UDropdownMenu
            v-if="isTeacher"
            :items="menuItems(group)"
          >
            <UButton
              icon="i-lucide-ellipsis-vertical"
              color="neutral"
              variant="ghost"
              size="sm"
              aria-label="Действия с группой"
            />
          </UDropdownMenu>
        </div>

        <div
          v-if="isTeacher"
          class="mt-4 flex items-center gap-2 rounded-lg bg-elevated/50 px-3 py-2"
        >
          <UIcon
            name="i-lucide-ticket"
            class="size-4 text-muted shrink-0"
          />
          <span class="font-mono text-sm text-toned truncate">{{ group.invite_code }}</span>
          <UButton
            icon="i-lucide-copy"
            color="neutral"
            variant="ghost"
            size="xs"
            class="ml-auto shrink-0"
            aria-label="Скопировать инвайт-код"
            @click="copy(group.invite_code, 'Инвайт-код скопирован')"
          />
        </div>

        <div
          v-if="isTeacher"
          class="mt-4 pt-4 border-t border-default"
        >
          <UButton
            label="Состав группы"
            icon="i-lucide-users"
            color="neutral"
            variant="subtle"
            block
            @click="openMembers(group)"
          />
        </div>
      </UCard>
    </div>

    <GroupFormModal
      v-model:open="formOpen"
      :group="editingGroup"
      @saved="load"
    />

    <GroupMembersModal
      v-model:open="membersOpen"
      :group-id="activeGroupId"
      @changed="load"
      @create-students="openBulkCreate"
    />

    <StudentBulkCreateModal
      v-model:open="bulkOpen"
      :groups="groups"
      :default-group-id="bulkGroupId"
      @created="onBulkCreated"
    />

    <CredentialsResultModal
      v-model:open="resultOpen"
      :items="resultItems"
    />

    <JoinGroupModal
      v-model:open="joinOpen"
      @joined="load"
    />

    <ConfirmModal
      v-model:open="confirmOpen"
      title="Удалить группу?"
      :description="groupToDelete
        ? `Группа «${groupToDelete.name}» и её назначения будут удалены. История попыток учеников сохранится.`
        : undefined"
      confirm-label="Удалить"
      confirm-color="error"
      :loading="deleting"
      @confirm="confirmDelete"
    />
  </div>
</template>
