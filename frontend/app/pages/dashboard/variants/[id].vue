<script setup lang="ts">
import type { TaskPreview, TaskResponse, VariantDetailResponse } from '~/types/api'

definePageMeta({ title: 'Вариант (КИМ)', roles: ['teacher', 'admin'] })

const route = useRoute()
const api = useVariantsApi()
const { downloadFile } = useApi()
const toast = useToast()
const { user, isAdmin } = useAuth()

const variantId = Number(route.params.id)

const variant = ref<VariantDetailResponse | null>(null)
const loading = ref(false)
const errorMessage = ref('')

const expanded = ref<Record<string, boolean>>({})
const editOpen = ref(false)
const editing = ref<TaskPreview | null>(null)
const search = ref('')
const visibilitySaving = ref(false)
const downloadingFiles = ref(false)

/** Есть ли в варианте вложенные файлы (тогда доступно скачивание архивом). */
const hasFiles = computed(
  () => (variant.value?.tasks ?? []).some(task => (task.files?.length ?? 0) > 0)
)

async function load() {
  if (!Number.isFinite(variantId)) {
    errorMessage.value = 'Некорректный номер варианта'
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    variant.value = await api.get(variantId)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить вариант')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function toggle(taskId: string) {
  expanded.value[taskId] = !expanded.value[taskId]
}

/** Короткое представление ключа для строки-заголовка задания. */
function keyPreview(key: string): string {
  return formatAnswerLines(key).replace(/\n/g, ' · ') || '—'
}

/** Показывать ли ключ задания таблицей (задания 25, 26, 27). */
function hasTableKey(task: TaskPreview): boolean {
  return answerTableConfig(task.number) !== null
}

function openEdit(task: TaskPreview) {
  editing.value = task
  editOpen.value = true
}

/** Может ли текущий пользователь менять доступ варианта (автор или администратор). */
const canManage = computed(
  () => !!variant.value
    && (isAdmin.value || (!!user.value && variant.value.author_id === user.value.id))
)

async function toggleVisibility() {
  const current = variant.value
  if (!current) {
    return
  }
  const next = !current.is_public
  visibilitySaving.value = true
  try {
    await api.setVisibility(current.id, next)
    variant.value = { ...current, is_public: next }
    toast.add({
      title: next ? 'Вариант теперь общий' : 'Вариант теперь личный',
      description: next ? 'Его видят все учителя.' : 'Его видите только вы.',
      color: 'success'
    })
  } catch (err) {
    toast.add({
      title: 'Не удалось изменить доступ',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    visibilitySaving.value = false
  }
}

/** Имя ZIP-архива по названию варианта (без запрещённых в ФС символов). */
function archiveFilename(): string {
  const safe = (variant.value?.title ?? `variant-${variantId}`)
    .replace(/[\\/:*?"<>|]+/g, '_')
    .trim()
  return `${safe || 'variant-files'}.zip`
}

/** Скачать все файлы варианта одним архивом (backend тянет их с kompege). */
async function downloadAllFiles(): Promise<void> {
  downloadingFiles.value = true
  try {
    await downloadFile(`/api/v1/files/variant/${variantId}/archive`, archiveFilename())
  } catch (err) {
    toast.add({
      title: 'Не удалось скачать файлы',
      description: apiErrorMessage(err, 'Архив недоступен'),
      color: 'error'
    })
  } finally {
    downloadingFiles.value = false
  }
}

const filteredTasks = computed(() => {
  const term = search.value.trim().toLowerCase()
  if (!term || !variant.value) {
    return variant.value?.tasks ?? []
  }
  return variant.value.tasks.filter((task) => {
    const text = htmlToPlainText(task.text).toLowerCase()
    const key = (task.key ?? '').toLowerCase()
    return text.includes(term) || key.includes(term)
  })
})

function onTaskSaved(task: TaskResponse) {
  if (!variant.value) {
    return
  }
  const index = variant.value.tasks.findIndex(item => item.task_id === task.id)
  const current = variant.value.tasks[index]
  if (current) {
    variant.value.tasks[index] = {
      ...current,
      key: task.key,
      text: task.text,
      comment: task.comment,
      solve_text: task.solve_text,
      is_hidden: task.is_hidden
    }
  }
  toast.add({ title: `Задача ${task.number} сохранена`, color: 'success' })
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
      <div class="flex items-center gap-3">
        <UButton
          to="/dashboard/variants"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          aria-label="Назад к списку вариантов"
        />
        <div class="min-w-0">
          <h1 class="text-xl font-semibold text-highlighted truncate">
            {{ variant ? variant.title : 'Вариант' }}
          </h1>
          <p class="text-sm text-muted">
            Предпросмотр заданий, ответов и решений.
          </p>
        </div>
      </div>
      <UInput
        v-if="variant"
        v-model="search"
        placeholder="Поиск по тексту задания или ключу"
        icon="i-lucide-search"
        class="w-full sm:w-64"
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

    <template v-else-if="variant">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <div class="flex flex-wrap items-center gap-2">
          <UBadge
            v-if="variant.external_kim"
            :label="`КИМ ${variant.external_kim}`"
            color="primary"
            variant="subtle"
            icon="i-lucide-hash"
          />
          <UBadge
            :label="`${variant.tasks_count} ${plural(variant.tasks_count, 'задание', 'задания', 'заданий')}`"
            color="neutral"
            variant="subtle"
            icon="i-lucide-list-checks"
          />
          <UBadge
            :label="variant.is_public ? 'Общий доступ' : 'Личный'"
            :color="variant.is_public ? 'success' : 'neutral'"
            variant="subtle"
            :icon="variant.is_public ? 'i-lucide-globe' : 'i-lucide-lock'"
          />
          <span
            v-if="variant.author_username"
            class="text-sm text-muted"
          >
            Автор: {{ variant.author_username }}
          </span>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <UButton
            v-if="hasFiles"
            label="Скачать все файлы"
            icon="i-lucide-download"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="downloadingFiles"
            @click="downloadAllFiles"
          />
          <UButton
            v-if="canManage"
            :label="variant.is_public ? 'Сделать личным' : 'Сделать общим'"
            :icon="variant.is_public ? 'i-lucide-lock' : 'i-lucide-globe'"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="visibilitySaving"
            @click="toggleVisibility"
          />
        </div>
      </div>
      <div class="space-y-3">
        <div
          v-for="task in filteredTasks"
          :key="task.task_id"
          class="rounded-xl border border-default bg-default"
        >
          <button
            type="button"
            class="w-full flex items-center gap-3 px-4 py-3 text-left"
            @click="toggle(task.task_id)"
          >
            <UBadge
              :label="String(task.number)"
              color="primary"
              variant="solid"
              size="sm"
            />
            <span class="flex-1 min-w-0 truncate text-sm text-toned">
              {{ htmlToPlainText(task.text) || 'Без условия' }}
            </span>
            <UBadge
              v-if="task.is_hidden"
              label="скрыта"
              color="warning"
              variant="subtle"
              size="sm"
              icon="i-lucide-eye-off"
            />
            <span class="font-mono text-sm text-highlighted shrink-0 max-w-40 truncate">{{ keyPreview(task.key) }}</span>
            <UIcon
              :name="expanded[task.task_id] ? 'i-lucide-chevron-up' : 'i-lucide-chevron-down'"
              class="size-4 text-muted shrink-0"
            />
          </button>

          <div
            v-if="expanded[task.task_id]"
            class="border-t border-default px-4 py-4 space-y-4"
          >
            <!-- Содержимое приходит с kompege.ru: очищается и рендерит формулы -->
            <!-- eslint-disable vue/no-v-html -->
            <div
              class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_p]:my-1 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
              v-html="renderTaskHtml(task.text)"
            />
            <!-- eslint-enable vue/no-v-html -->

            <!-- eslint-enable vue/no-v-html -->

            <div class="space-y-2">
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Ответ (ключ)
              </p>
              <AnswerTable
                v-if="hasTableKey(task)"
                :model-value="task.key"
                :rows="answerTableConfig(task.number)?.rows ?? 0"
                :cols="answerTableConfig(task.number)?.cols ?? 0"
                readonly
              />
              <span
                v-else
                class="font-mono whitespace-pre-line text-sm text-highlighted"
              >{{ formatAnswerLines(task.key) || '—' }}</span>
            </div>

            <div
              v-if="task.files.length"
              class="space-y-2"
            >
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Файлы
              </p>
              <div class="flex flex-wrap gap-2">
                <a
                  v-for="file in task.files"
                  :key="file.id"
                  :href="fileDownloadUrl(file.id)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="inline-flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-toned hover:bg-elevated/60 transition-colors"
                >
                  <UIcon
                    :name="isImageFile(file.name) ? 'i-lucide-image' : 'i-lucide-file'"
                    class="size-4 text-muted"
                  />
                  <span class="max-w-56 truncate">{{ file.name }}</span>
                  <UBadge
                    :label="fileExtension(file.name) || 'file'"
                    color="neutral"
                    variant="subtle"
                    size="sm"
                  />
                </a>
              </div>
              <img
                v-for="file in task.files.filter(f => isImageFile(f.name))"
                :key="`preview-${file.id}`"
                :src="fileDownloadUrl(file.id)"
                :alt="file.name"
                class="max-h-72 rounded-lg border border-default"
                loading="lazy"
              >
            </div>

            <div
              v-if="task.solve_text"
              class="space-y-1"
            >
              <p class="text-xs font-medium text-muted uppercase tracking-wide">
                Решение
              </p>
              <!-- eslint-disable vue/no-v-html -->
              <div
                class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_p]:my-1 [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2"
                v-html="renderTaskHtml(task.solve_text)"
              />
              <!-- eslint-enable vue/no-v-html -->
            </div>

            <div
              v-if="task.comment"
              class="text-xs text-muted"
            >
              Источник: {{ task.comment }}
            </div>

            <div
              v-if="canManage"
              class="flex justify-end"
            >
              <UButton
                label="Редактировать задачу"
                icon="i-lucide-pencil"
                color="neutral"
                variant="subtle"
                size="sm"
                @click="openEdit(task)"
              />
            </div>
          </div>
        </div>

        <div
          v-if="!variant.tasks.length"
          class="rounded-xl border border-dashed border-default p-10 text-center text-sm text-muted"
        >
          В этом варианте нет заданий.
        </div>
        <div
          v-else-if="!filteredTasks.length"
          class="rounded-xl border border-dashed border-default p-10 text-center text-sm text-muted"
        >
          По запросу ничего не найдено.
        </div>
      </div>
    </template>

    <TaskEditModal
      v-model:open="editOpen"
      :task="editing"
      @saved="onTaskSaved"
    />
  </div>
</template>
