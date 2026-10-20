<script setup lang="ts">
import type { KnowledgeTask } from '~/types/api'

/**
 * Выбор заданий из базы знаний для добавления в вариант (ТЗ, раздел 8).
 * Задания хранятся по предмету варианта; уже добавленные в вариант тоже видны
 * (для подборок повторы допустимы).
 */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  variantId: number
  subject: string
}>()

const emit = defineEmits<{ added: [] }>()

const api = useKnowledgeApi()
const toast = useToast()

const tasks = ref<KnowledgeTask[]>([])
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')
const selectedIds = ref<string[]>([])
const adding = ref(false)

const selectedCount = computed(() => selectedIds.value.length)

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term) {
    return tasks.value
  }
  return tasks.value.filter(task =>
    (task.text || '').toLowerCase().includes(term)
    || (task.key || '').toLowerCase().includes(term)
  )
})

/** Группировка по общему условию (stimulus) для наглядности. */
const groups = computed(() => {
  const map = new Map<string, { key: string, stimulus: KnowledgeTask['stimulus'], tasks: KnowledgeTask[] }>()
  for (const task of filtered.value) {
    const key = task.stimulus_id ?? '__none__'
    if (!map.has(key)) {
      map.set(key, { key, stimulus: task.stimulus, tasks: [] })
    }
    map.get(key)!.tasks.push(task)
  }
  return [...map.values()].sort((a, b) => {
    if (a.key === '__none__') return 1
    if (b.key === '__none__') return -1
    return 0
  })
})

function isSelected(taskId: string): boolean {
  return selectedIds.value.includes(taskId)
}

function toggle(taskId: string) {
  selectedIds.value = isSelected(taskId)
    ? selectedIds.value.filter(id => id !== taskId)
    : [...selectedIds.value, taskId]
}

function toggleGroup(group: { tasks: KnowledgeTask[] }) {
  const ids = group.tasks.map(task => task.task_id)
  const allSelected = ids.every(isSelected)
  selectedIds.value = allSelected
    ? selectedIds.value.filter(id => !ids.includes(id))
    : [...new Set([...selectedIds.value, ...ids])]
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  selectedIds.value = []
  try {
    tasks.value = await api.listTasks({ subject: props.subject })
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить базу знаний')
  } finally {
    loading.value = false
  }
}

watch(open, (value) => {
  if (value) {
    load()
  }
})

async function confirm() {
  if (!selectedIds.value.length) {
    return
  }
  adding.value = true
  try {
    const result = await api.addTasksToVariant(props.variantId, selectedIds.value)
    toast.add({
      title: 'Задания добавлены',
      description: `В варианте теперь ${result.tasks_count} заданий`,
      color: 'success'
    })
    open.value = false
    emit('added')
  } catch (err) {
    toast.add({
      title: 'Не удалось добавить задания',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    adding.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Добавить из базы знаний"
    description="Выберите задания по предмету варианта"
    :ui="{ content: 'sm:max-w-3xl' }"
  >
    <template #body>
      <div class="space-y-4">
        <UInput
          v-model="search"
          placeholder="Поиск по тексту или ответу"
          icon="i-lucide-search"
          class="w-full"
        />

        <div
          v-if="loading"
          class="flex items-center justify-center py-12"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>

        <UAlert
          v-else-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <div
          v-else-if="!filtered.length"
          class="py-8 text-center text-sm text-muted"
        >
          В базе знаний нет заданий по предмету.
        </div>

        <div
          v-else
          class="max-h-[60vh] space-y-4 overflow-auto pr-1"
        >
          <div
            v-for="group in groups"
            :key="group.key"
            class="space-y-2"
          >
            <div
              v-if="group.stimulus"
              class="rounded-lg border border-default bg-elevated/40 p-2"
            >
              <div class="flex flex-wrap items-center gap-2">
                <UCheckbox
                  :model-value="group.tasks.every(task => isSelected(task.task_id))"
                  aria-label="Выбрать все задания условия"
                  @update:model-value="toggleGroup(group)"
                />
                <UBadge
                  :label="group.stimulus.numbers ? `№${group.stimulus.numbers} · ${group.tasks.length} зад.` : `Общее условие · ${group.tasks.length} зад.`"
                  color="primary"
                  variant="subtle"
                />
                <span
                  v-if="group.stimulus.title"
                  class="text-sm font-medium text-highlighted"
                >{{ group.stimulus.title }}</span>
              </div>
            </div>

            <label
              v-for="task in group.tasks"
              :key="task.task_id"
              class="flex cursor-pointer items-start gap-3 rounded-lg border border-default p-3 hover:bg-elevated/40"
            >
              <UCheckbox
                :model-value="isSelected(task.task_id)"
                class="mt-1"
                aria-label="Выбрать задание"
                @update:model-value="toggle(task.task_id)"
              />
              <div class="min-w-0 flex-1 space-y-1">
                <div class="flex flex-wrap items-center gap-2">
                  <UBadge
                    :label="`№${task.exam_number ?? task.number}`"
                    color="neutral"
                    variant="subtle"
                  />
                  <UBadge
                    :label="task.answer_type"
                    color="neutral"
                    variant="outline"
                  />
                </div>
                <div class="line-clamp-2 text-sm text-toned">
                  <TaskHtml :html="task.text" />
                </div>
              </div>
            </label>
          </div>
        </div>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-between gap-2">
        <UBadge
          :label="`Выбрано: ${selectedCount}`"
          color="neutral"
          variant="subtle"
        />
        <div class="flex items-center gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="open = false"
          />
          <UButton
            label="Добавить"
            icon="i-lucide-check"
            color="primary"
            :loading="adding"
            :disabled="!selectedCount"
            @click="confirm"
          />
        </div>
      </div>
    </template>
  </UModal>
</template>
