<script setup lang="ts">
import type { GroupDetailResponse } from '~/types/api'

/**
 * Состав группы: список учеников, добавление/исключение (для учителя)
 * и инвайт-код для приглашения.
 */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ groupId: number | null }>()
const emit = defineEmits<{ changed: [] }>()

const api = useGroupsApi()
const auth = useAuth()
const { copy } = useCopyToClipboard()
const toast = useToast()

const group = ref<GroupDetailResponse | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const newUsername = ref('')
const adding = ref(false)
const removingId = ref<string | null>(null)
const pendingRemove = ref<{ id: string, username: string } | null>(null)

const canManage = computed(() => auth.isTeacher.value)

async function load() {
  if (!props.groupId) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    group.value = await api.get(props.groupId)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить группу')
  } finally {
    loading.value = false
  }
}

watch(open, (value) => {
  if (value) {
    group.value = null
    newUsername.value = ''
    pendingRemove.value = null
    load()
  }
})

async function addStudent() {
  if (!group.value) {
    return
  }
  const username = newUsername.value.trim()
  if (!username) {
    return
  }
  adding.value = true
  try {
    const res = await api.addStudent(group.value.id, { username })
    toast.add({ title: res.message, color: 'success' })
    newUsername.value = ''
    await load()
    emit('changed')
  } catch (err) {
    toast.add({
      title: 'Не удалось добавить ученика',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    adding.value = false
  }
}

async function confirmRemove() {
  if (!group.value || !pendingRemove.value) {
    return
  }
  const { id } = pendingRemove.value
  removingId.value = id
  try {
    const res = await api.removeStudent(group.value.id, id)
    toast.add({ title: res.message, color: 'success' })
    pendingRemove.value = null
    await load()
    emit('changed')
  } catch (err) {
    toast.add({
      title: 'Не удалось исключить ученика',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    removingId.value = null
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="group?.name || 'Состав группы'"
    :description="group ? `Учеников в группе: ${group.students.length}` : undefined"
    :ui="{ content: 'sm:max-w-xl' }"
  >
    <template #body>
      <div class="space-y-5">
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <div
          v-if="loading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>

        <template v-else-if="group">
          <div class="rounded-lg border border-default p-3">
            <div class="flex items-center justify-between gap-3">
              <div class="min-w-0">
                <p class="text-xs uppercase tracking-wide text-muted">
                  Инвайт-код
                </p>
                <p class="font-mono text-lg font-semibold text-highlighted truncate">
                  {{ group.invite_code }}
                </p>
              </div>
              <UButton
                label="Скопировать"
                icon="i-lucide-copy"
                color="neutral"
                variant="subtle"
                size="sm"
                @click="copy(group.invite_code, 'Инвайт-код скопирован')"
              />
            </div>
            <p class="text-xs text-muted mt-2">
              Передайте код ученикам — они вступят в группу самостоятельно.
            </p>
          </div>

          <div
            v-if="canManage"
            class="flex items-end gap-2"
          >
            <UFormField
              label="Добавить ученика по логину"
              class="flex-1"
            >
              <UInput
                v-model="newUsername"
                placeholder="ivan_petrov"
                icon="i-lucide-user-plus"
                class="w-full"
                @keyup.enter="addStudent"
              />
            </UFormField>
            <UButton
              label="Добавить"
              icon="i-lucide-plus"
              color="primary"
              :loading="adding"
              :disabled="!newUsername.trim()"
              @click="addStudent"
            />
          </div>

          <div>
            <p class="text-sm font-medium text-highlighted mb-2">
              Ученики
            </p>

            <div
              v-if="!group.students.length"
              class="rounded-lg border border-dashed border-default py-8 text-center text-sm text-muted"
            >
              В группе пока нет учеников
            </div>

            <ul
              v-else
              class="divide-y divide-default rounded-lg border border-default"
            >
              <li
                v-for="student in group.students"
                :key="student.id"
                class="flex items-center justify-between gap-3 px-3 py-2"
              >
                <div class="flex items-center gap-2 min-w-0">
                  <UAvatar
                    :alt="student.username"
                    size="sm"
                  />
                  <span class="truncate text-sm text-highlighted">{{ student.username }}</span>
                </div>

                <div
                  v-if="canManage"
                  class="shrink-0"
                >
                  <template v-if="pendingRemove?.id === student.id">
                    <div class="flex items-center gap-1">
                      <span class="text-xs text-muted mr-1">Исключить?</span>
                      <UButton
                        label="Да"
                        color="error"
                        size="xs"
                        :loading="removingId === student.id"
                        @click="confirmRemove"
                      />
                      <UButton
                        label="Нет"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        @click="pendingRemove = null"
                      />
                    </div>
                  </template>
                  <UButton
                    v-else
                    icon="i-lucide-user-minus"
                    color="error"
                    variant="ghost"
                    size="xs"
                    aria-label="Исключить из группы"
                    @click="pendingRemove = { id: student.id, username: student.username }"
                  />
                </div>
              </li>
            </ul>
          </div>
        </template>
      </div>
    </template>

    <template #footer>
      <div class="flex items-center justify-end w-full">
        <UButton
          label="Закрыть"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
      </div>
    </template>
  </UModal>
</template>
