<script setup lang="ts">
import type { KnowledgeTask, StimulusResponse } from '~/types/api'
import { groupNumbersLabel, shouldShowStimulus } from '~/utils/stimulus'
import { apiErrorMessage } from '~/composables/useApi'

/**
 * Создание и редактирование группы номеров (stimulus) — отдельная страница базы
 * знаний (ТЗ, раздел 8). Группа — это общее условие, которое видят ученики над
 * заданиями блока (например, инф. 19–21). Раньше это делалось в модалке; на
 * странице помещается состав группы и предпросмотр «как увидят ученики».
 *
 * Маршрут: `/dashboard/knowledge-group?subject=informatics[&stimulus=<id>][&numbers=19–21]`.
 * Вход — из базы знаний («Изменить группу») и из формы задания («Создать группу»).
 */
definePageMeta({ title: 'Группа номеров', roles: ['teacher', 'admin'] })

const route = useRoute()
const router = useRouter()
const constructorApi = useConstructorApi()
const knowledgeApi = useKnowledgeApi()
const toast = useToast()
const { user, isAdmin } = useAuth()

const subject = computed(() => String(route.query.subject ?? ''))
const editingStimulusId = computed(() => {
  const value = route.query.stimulus
  return typeof value === 'string' && value ? value : null
})
const isEdit = computed(() => editingStimulusId.value !== null)

/**
 * Править существующую группу может только её автор или администратор.
 * Создание новой группы (нет stimulus) доступно любому учителю предмета.
 */
const canEditGroup = computed(() => {
  if (!isEdit.value) return true
  if (isAdmin.value) return true
  const authorId = stimulus.value?.author_id
  return authorId != null && authorId === user.value?.id
})

const numbers = ref('')
const title = ref('')
const content = ref('')
/** Демо-ответы для предпросмотра (только на странице, не сохраняются). */
const previewAnswers = ref<Record<string, string>>({})

const stimulus = ref<StimulusResponse | null>(null)
const tasks = ref<KnowledgeTask[]>([])
const loading = ref(true)
const saving = ref(false)
const removingTaskId = ref<string | null>(null)
const deleting = ref(false)
const deleteOpen = ref(false)
/** Быстрое добавление номеров в группу: строка вида «19, 20, 21» или «19-21». */
const newNumbers = ref('')

/** Подпись группы: сохранённая метка, иначе вывод из состава участников. */
const computedNumbers = computed(() => groupNumbersLabel(numbers.value, tasks.value))

function shortText(html: string | null | undefined): string {
  return (html ?? '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
}

function taskNumber(task: KnowledgeTask): number {
  return task.exam_number ?? task.number
}

/** Править/убирать из группы можно только свои задания (у администратора — любые). */
function canManageTask(task: KnowledgeTask): boolean {
  return isAdmin.value || (task.author_id != null && task.author_id === user.value?.id)
}

// ------------------------------------------------------------------ загрузка

async function loadTasks() {
  if (!subject.value || !editingStimulusId.value) {
    tasks.value = []
    return
  }
  try {
    tasks.value = await knowledgeApi.listTasks({
      subject: subject.value,
      stimulus_id: editingStimulusId.value,
      limit: 200
    })
  } catch (err) {
    toast.add({ title: 'Не удалось загрузить состав группы', description: apiErrorMessage(err), color: 'error' })
  }
}

async function loadStimulus() {
  if (!editingStimulusId.value) {
    stimulus.value = null
    return
  }
  try {
    stimulus.value = await constructorApi.getStimulus(editingStimulusId.value)
    numbers.value = stimulus.value.numbers ?? ''
    title.value = stimulus.value.title ?? ''
    content.value = stimulus.value.content ?? ''
  } catch (err) {
    toast.add({ title: 'Не удалось загрузить группу', description: apiErrorMessage(err), color: 'error' })
    goBack()
  }
}

onMounted(async () => {
  loading.value = true
  try {
    if (isEdit.value) {
      await Promise.all([loadStimulus(), loadTasks()])
    } else {
      numbers.value = String(route.query.numbers ?? '').trim()
    }
  } finally {
    loading.value = false
  }
})

// ------------------------------------------------------------------- правка

async function save() {
  if (saving.value) return
  if (!canEditGroup.value) {
    toast.add({ title: 'Изменить чужую группу может только её автор', color: 'error' })
    return
  }
  if (!subject.value) {
    toast.add({ title: 'Не указан предмет', color: 'error' })
    return
  }
  if (!content.value.trim() && !title.value.trim() && !numbers.value.trim()) {
    toast.add({ title: 'Заполните номера, текст или заголовок группы', color: 'error' })
    return
  }
  saving.value = true
  try {
    if (isEdit.value && stimulus.value) {
      stimulus.value = await constructorApi.updateStimulus(stimulus.value.id, {
        title: title.value.trim() || null,
        // Пустая строка — вернуть авто-подпись из состава участников.
        numbers: numbers.value.trim(),
        content: content.value
      })
      toast.add({ title: 'Группа обновлена', color: 'success' })
    } else {
      const created = await constructorApi.createStimulus({
        subject: subject.value,
        title: title.value.trim() || null,
        numbers: numbers.value.trim() || null,
        content: content.value
      })
      toast.add({ title: 'Группа создана', color: 'success' })
      // Переходим в режим правки созданной группы: видно состав и предпросмотр.
      await router.replace({ query: { ...route.query, stimulus: created.id } })
      stimulus.value = created
      return
    }
    goBack()
  } catch (err) {
    toast.add({ title: 'Не удалось сохранить группу', description: apiErrorMessage(err), color: 'error' })
  } finally {
    saving.value = false
  }
}

async function removeFromGroup(task: KnowledgeTask) {
  if (!canEditGroup.value) {
    toast.add({ title: 'Убрать задание из чужой группы может только её автор', color: 'error' })
    return
  }
  removingTaskId.value = task.task_id
  try {
    await knowledgeApi.updateTask(task.task_id, { stimulus_id: null })
    toast.add({ title: 'Задание убрано из группы', color: 'success' })
    await loadTasks()
  } catch (err) {
    toast.add({ title: 'Не удалось убрать задание', description: apiErrorMessage(err), color: 'error' })
  } finally {
    removingTaskId.value = null
  }
}

// ----------------------------------------- добавление номеров в состав группы

/** Разбирает строку «19, 20, 21» или «19-21» в список номеров без дублей. */
function parseNumbers(raw: string): number[] {
  const result: number[] = []
  for (const chunk of raw.split(/[,;\s]+/)) {
    const part = chunk.trim()
    if (!part) continue
    const range = part.match(/^(\d+)\s*[-–—]\s*(\d+)$/)
    if (range) {
      const from = Number(range[1])
      const to = Number(range[2])
      if (Number.isFinite(from) && Number.isFinite(to)) {
        for (let n = Math.min(from, to); n <= Math.max(from, to); n += 1) result.push(n)
      }
      continue
    }
    const single = Number(part)
    if (Number.isInteger(single) && single >= 1) result.push(single)
  }
  return [...new Set(result)].sort((a, b) => a - b)
}

const parsedNewNumbers = computed(() => parseNumbers(newNumbers.value))
const numbersAlreadyInGroup = computed(
  () => new Set(tasks.value.map(task => taskNumber(task)))
)

/** Открывает редактор задания с предзаполненным номером и группой. */
function openNewNumber(number: number, rest: number[] = []) {
  router.push({
    path: '/dashboard/task',
    query: {
      subject: subject.value,
      // Возврат к списку группы: stimulus task.vue добавит сам.
      returnTo: route.path,
      stimulus: stimulus.value?.id ?? '',
      exam_number: String(number),
      ...(rest.length ? { pending: rest.join(',') } : {})
    }
  })
}

/**
 * «Добавить номера»: задание создаётся в редакторе (с ответом), поэтому
 * открываем первый номер, а остальные встают в очередь (`pending`).
 */
function addNumbersToGroup() {
  if (!canEditGroup.value) {
    toast.add({ title: 'Добавлять номера может только автор группы', color: 'error' })
    return
  }
  if (!stimulus.value || !subject.value) {
    toast.add({ title: 'Сначала сохраните группу', color: 'error' })
    return
  }
  const skip = numbersAlreadyInGroup.value
  const toCreate = parsedNewNumbers.value.filter(number => !skip.has(number))
  if (toCreate.length === 0) {
    toast.add({ title: 'Нечего добавлять: проверьте номера', color: 'error' })
    return
  }
  const [first, ...rest] = toCreate
  if (first === undefined) return
  openNewNumber(first, rest)
}

/** Открыть задание-номер в полном редакторе и вернуться в эту группу. */
function openTask(task: KnowledgeTask) {
  router.push({
    path: '/dashboard/task',
    query: {
      subject: subject.value,
      task: task.task_id,
      returnTo: route.path,
      stimulus: stimulus.value?.id ?? ''
    }
  })
}

async function deleteGroup(withTasks: boolean) {
  if (!stimulus.value || deleting.value) return
  if (!canEditGroup.value) {
    toast.add({ title: 'Удалить чужую группу может только её автор', color: 'error' })
    return
  }
  deleting.value = true
  try {
    await constructorApi.deleteStimulus(stimulus.value.id, { withTasks })
    toast.add({
      title: withTasks ? 'Группа и её задания удалены' : 'Группа удалена',
      color: 'success'
    })
    deleteOpen.value = false
    goBack()
  } catch (err) {
    toast.add({ title: 'Не удалось удалить группу', description: apiErrorMessage(err), color: 'error' })
  } finally {
    deleting.value = false
  }
}

function goBack() {
  router.push('/dashboard/knowledge')
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <UButton
          label="К базе знаний"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="link"
          size="xs"
          class="-ml-2"
          @click="goBack"
        />
        <div class="flex flex-wrap items-center gap-2">
          <h1 class="text-xl font-semibold text-highlighted">
            {{ isEdit ? 'Группа номеров' : 'Новая группа номеров' }}
          </h1>
          <UBadge
            v-if="stimulus?.kb_number != null"
            :label="`№${stimulus.kb_number}`"
            color="primary"
            variant="solid"
          />
        </div>
        <p class="text-sm text-muted">
          Общее условие для блока заданий — например, инф. 19–21 или ист. 9–12.
          Одно условие показывается ученику над всеми заданиями группы.
        </p>
      </div>
      <div class="flex items-center gap-2">
        <UButton
          v-if="isEdit && canEditGroup"
          color="error"
          variant="ghost"
          :loading="deleting"
          @click="deleteOpen = true"
        >
          Удалить группу
        </UButton>
        <UButton
          v-if="canEditGroup"
          :label="isEdit ? 'Сохранить' : 'Создать группу'"
          icon="i-lucide-check"
          color="primary"
          :loading="saving"
          @click="save"
        />
      </div>
    </div>

    <UAlert
      v-if="isEdit && !canEditGroup"
      color="warning"
      variant="subtle"
      icon="i-lucide-lock"
      title="Группа принадлежит другому учителю"
      description="Просматривать её можно, но менять состав и содержимое — только автору или администратору."
    />

    <div
      v-if="loading"
      class="py-10 text-center text-sm text-muted"
    >
      Загрузка…
    </div>

    <div
      v-else
      class="grid grid-cols-1 gap-4 lg:grid-cols-2"
    >
      <!-- ---------------------------------------------------- форма группы -->
      <UCard>
        <template #header>
          <h2 class="text-base font-semibold text-highlighted">
            Параметры группы
          </h2>
        </template>
        <div class="space-y-4">
          <UFormField
            label="Номера группы"
            help="Например 19–21, 9–12. Пусто — подпись выводится из состава участников"
          >
            <UInput
              v-model="numbers"
              placeholder="19–21"
              class="w-full"
              :disabled="!canEditGroup"
            />
          </UFormField>
          <UFormField label="Заголовок (опционально)">
            <UInput
              v-model="title"
              placeholder="КИМ ... · задания 19–21"
              class="w-full"
              :disabled="!canEditGroup"
            />
          </UFormField>
          <UFormField
            label="Общее условие"
            help="Текст источника, изображения, схемы и таблицы можно совмещать в одном условии"
          >
            <TinyRichEditor
              v-model="content"
              :disabled="!canEditGroup"
              placeholder="Текст источника, который видят ученики над заданиями группы…"
            />
          </UFormField>
        </div>
      </UCard>

      <!-- ------------------------------------------------------- предпросмотр -->
      <UCard>
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <h2 class="text-base font-semibold text-highlighted">
              Предпросмотр для ученика
            </h2>
            <UBadge
              v-if="computedNumbers"
              :label="`№${computedNumbers}`"
              color="primary"
              variant="subtle"
              size="sm"
            />
          </div>
        </template>

        <div
          v-if="isEdit && tasks.length === 0"
          class="rounded-md border border-dashed border-default p-4 text-center text-sm text-muted"
        >
          В группе пока нет заданий. Условие увидят ученики, как только задания
          блока будут привязаны к этой группе.
        </div>

        <div
          v-else
          class="max-h-[32rem] space-y-4 overflow-auto pr-1"
        >
          <!-- Как выглядит группа целиком -->
          <div class="space-y-2 rounded-xl border border-default bg-elevated/40 p-4">
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                v-if="computedNumbers"
                :label="`№${computedNumbers}`"
                color="primary"
                variant="subtle"
                size="sm"
              />
              <p
                v-if="title.trim()"
                class="text-sm font-semibold text-highlighted"
              >
                {{ title }}
              </p>
            </div>
            <div
              v-if="content.trim()"
              class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
            >
              <TaskHtml :html="content" />
            </div>
            <p
              v-else
              class="text-sm italic text-muted"
            >
              Условие пока пустое.
            </p>
          </div>

          <!-- Как выглядит каждое задание группы -->
          <div
            v-for="task in tasks"
            :key="task.task_id"
            class="space-y-3 rounded-xl border border-default p-4"
          >
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                :label="`№${taskNumber(task)}`"
                color="primary"
                variant="solid"
                size="sm"
              />
              <UBadge
                v-if="task.max_score"
                :label="`${task.max_score} б.`"
                color="neutral"
                variant="subtle"
                size="sm"
              />
            </div>

            <!-- У задания 19 текст условия может дублировать текст задания -->
            <div
              v-if="shouldShowStimulus({ content }, task.text)"
              class="rounded-lg bg-elevated/60 px-3 py-2 text-sm text-toned"
            >
              <p class="mb-1 text-xs font-medium uppercase tracking-wide text-muted">
                {{ computedNumbers ? `Группа номеров №${computedNumbers}` : 'Общее условие' }}
              </p>
              <TaskHtml :html="content" />
            </div>

            <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1">
              <TaskHtml :html="task.text" />
            </div>

            <AnswerWidget
              :model-value="previewAnswers[task.task_id] ?? ''"
              :answer-type="task.answer_type"
              :spec="task.answer_spec"
              @update:model-value="previewAnswers[task.task_id] = $event"
            />
          </div>
        </div>
      </UCard>

      <!-- ---------------------------------------------------------- состав -->
      <UCard
        v-if="isEdit"
        class="lg:col-span-2"
      >
        <template #header>
          <div class="flex items-center justify-between gap-2">
            <h2 class="text-base font-semibold text-highlighted">
              Состав группы
            </h2>
            <p class="text-xs text-muted">
              Убрать — задание останется в базе знаний
            </p>
          </div>
        </template>

        <!-- Быстрое создание номеров группы -->
        <div
          v-if="canEditGroup"
          class="mb-3 flex flex-col gap-2 rounded-md border border-default p-3 sm:flex-row sm:items-end"
        >
          <div class="flex-1">
            <label class="mb-1 block text-sm font-medium text-toned">
              Добавить номера этой группы
            </label>
            <UInput
              v-model="newNumbers"
              placeholder="Например: 19, 20, 21 или 19-21"
              class="w-full"
              @keyup.enter="addNumbersToGroup"
            />
            <p class="mt-1 text-xs text-muted">
              Откроется редактор задания с этим номером и группой; после сохранения —
              следующий номер из списка.
              <template v-if="parsedNewNumbers.length">
                Номеров к добавлению: {{ parsedNewNumbers.length }} шт.
              </template>
            </p>
          </div>
          <UButton
            label="Добавить номера"
            icon="i-lucide-plus"
            color="primary"
            :disabled="parsedNewNumbers.length === 0"
            @click="addNumbersToGroup"
          />
        </div>

        <div
          v-if="tasks.length === 0"
          class="rounded-md border border-dashed border-default p-3 text-center text-sm text-muted"
        >
          В группе пока нет заданий
        </div>
        <div
          v-else
          class="divide-y divide-default"
        >
          <div
            v-for="task in tasks"
            :key="task.task_id"
            class="flex items-center gap-2 py-2"
          >
            <UBadge
              :label="`№${taskNumber(task)}`"
              color="neutral"
              variant="subtle"
              size="sm"
            />
            <div class="min-w-0 flex-1 truncate text-sm text-muted">
              {{ shortText(task.text).slice(0, 120) || 'Без текста' }}
            </div>
            <UButton
              size="xs"
              color="primary"
              variant="ghost"
              @click="openTask(task)"
            >
              Открыть
            </UButton>
            <UButton
              v-if="canEditGroup && canManageTask(task)"
              size="xs"
              color="neutral"
              variant="ghost"
              :loading="removingTaskId === task.task_id"
              @click="removeFromGroup(task)"
            >
              Убрать
            </UButton>
          </div>
        </div>
      </UCard>
    </div>

    <!-- Выбор способа удаления группы -->
    <UModal
      v-model:open="deleteOpen"
      title="Удалить группу номеров?"
      description="Группа — это общее условие для блока заданий."
    >
      <template #body>
        <div class="space-y-3">
          <p class="text-sm text-toned">
            <template v-if="tasks.length">
              В группе {{ tasks.length }}
              {{ tasks.length === 1 ? 'задание' : 'заданий' }}. Можно удалить только
              группу — задания останутся в базе знаний, но потеряют общее условие.
              Либо удалить группу вместе с заданиями.
            </template>
            <template v-else>
              В группе нет заданий — удаление снимает только общее условие.
            </template>
          </p>
          <UAlert
            v-if="tasks.some(task => task.uses_count)"
            color="warning"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            description="Некоторые задания входят в варианты: удаление вместе с группой уберёт их и из вариантов."
          />
        </div>
      </template>
      <template #footer>
        <div class="flex w-full flex-col gap-2 sm:flex-row sm:justify-end">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="deleteOpen = false"
          />
          <UButton
            v-if="tasks.length"
            label="Удалить только группу"
            color="neutral"
            variant="subtle"
            :loading="deleting"
            @click="deleteGroup(false)"
          />
          <UButton
            :label="tasks.length ? `Удалить группу и ${tasks.length} зад.` : 'Удалить группу'"
            color="error"
            :loading="deleting"
            @click="deleteGroup(tasks.length > 0)"
          />
        </div>
      </template>
    </UModal>
  </div>
</template>
