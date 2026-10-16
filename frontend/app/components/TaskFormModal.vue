<script setup lang="ts">
import type { StimulusResponse, SubjectProfile, TaskPreview } from '~/types/api'

/**
 * Форма задания конструктора (Этап 2, ТЗ разделы 5, 8): создание и правка.
 *
 * Набор полей зависит от типа ответа (`answer_type`): для «соответствия»,
 * «пропусков», «последовательности», «множественного выбора», «короткого текста»
 * и «развёрнутого ответа» показывается свой редактор разметки (`answer_spec`).
 * Данные профиля предмета (номера, части, баллы, допустимые типы) приходят
 * из backend, чтобы не дублировать структуру экзамена во фронтенде.
 */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  variantId: number
  subject: string
  profile: SubjectProfile | null
  task: TaskPreview | null
}>()

const emit = defineEmits<{ saved: [] }>()

const api = useConstructorApi()
const toast = useToast()

const ANSWER_TYPE_LABELS: Record<string, string> = {
  text: 'Краткий ответ',
  table: 'Таблица (информатика)',
  matching: 'Соответствие',
  gap_table: 'Пропуски в таблице',
  sequence_order: 'Последовательность',
  multi_select: 'Множественный выбор',
  short_text: 'Короткий текст',
  extended: 'Развёрнутый ответ (Часть 2)'
}

const STRATEGY_LABELS: Record<string, string> = {
  exact: 'Точное совпадение',
  positional: 'Позиционная (соответствия, пропуски)',
  set: 'Множество (порядок не важен)',
  per_value: 'По значению'
}

const saving = ref(false)
const errorMessage = ref('')

// --- основные поля задания
const examNumber = ref<number>(1)
const answerType = ref('text')
const text = ref('')
const key = ref('')
const comment = ref('')
const solveText = ref('')

// --- разметка ответа
const rowsText = ref('')
const optionsText = ref('')
const specKey = ref('')
const allowRepeats = ref(false)
const cellsText = ref('')
const itemsText = ref('')
const acceptedText = ref('')
const shortTextMode = ref<'strict' | 'lenient'>('lenient')
const extendedFields = ref<Array<{ label: string, type: string, max_length: number | null }>>([])

// --- правила проверки
const strategy = ref('')
const scoringParamsText = ref('')

// --- общее условие (stimulus)
const stimuli = ref<StimulusResponse[]>([])
const stimulusId = ref<string>('')
const stimulusFormOpen = ref(false)
const stimulusKind = ref('text')
const stimulusTitle = ref('')
const stimulusContent = ref('')
const stimulusSaving = ref(false)

// --- медиа
const fileInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)

const isEdit = computed(() => !!props.task)

const currentSpec = computed(
  () => props.profile?.tasks.find(item => item.exam_number === examNumber.value) ?? null
)

const allowedTypes = computed(
  () => currentSpec.value?.answer_types ?? props.profile?.answer_types ?? []
)

watch(examNumber, () => {
  if (allowedTypes.value.length && !allowedTypes.value.includes(answerType.value)) {
    answerType.value = allowedTypes.value[0] ?? 'text'
  }
})

watch(open, async (value) => {
  if (!value) {
    return
  }
  errorMessage.value = ''
  stimulusFormOpen.value = false

  if (props.task) {
    fillFromTask(props.task)
  } else {
    fillDefaults()
  }

  await loadStimuli()
})

function listToText(value: unknown): string {
  return Array.isArray(value) ? value.map(item => String(item)).join('\n') : ''
}

function textToList(value: string): string[] {
  return value
    .split('\n')
    .map(line => line.trim())
    .filter(Boolean)
}

function fillDefaults() {
  examNumber.value = props.profile?.tasks[0]?.exam_number ?? 1
  answerType.value = allowedTypes.value[0] ?? 'text'
  text.value = ''
  key.value = ''
  comment.value = ''
  solveText.value = ''
  rowsText.value = ''
  optionsText.value = ''
  specKey.value = ''
  allowRepeats.value = false
  cellsText.value = ''
  itemsText.value = ''
  acceptedText.value = ''
  shortTextMode.value = 'lenient'
  extendedFields.value = []
  strategy.value = ''
  scoringParamsText.value = ''
  stimulusId.value = ''
}

function fillFromTask(task: TaskPreview) {
  examNumber.value = task.exam_number ?? props.profile?.tasks[0]?.exam_number ?? 1
  answerType.value = task.answer_type ?? allowedTypes.value[0] ?? 'text'
  text.value = task.text ?? ''
  key.value = task.key ?? ''
  comment.value = task.comment ?? ''
  solveText.value = task.solve_text ?? ''
  stimulusId.value = task.stimulus_id ?? ''

  const spec = (task.answer_spec ?? {}) as Record<string, unknown>
  rowsText.value = listToText(spec.rows)
  optionsText.value = listToText(spec.options)
  specKey.value = typeof spec.key === 'string' ? spec.key : ''
  allowRepeats.value = Boolean(spec.allow_repeats)
  cellsText.value = listToText(spec.cells)
  itemsText.value = listToText(spec.items)
  acceptedText.value = listToText(spec.accepted)
  shortTextMode.value = spec.mode === 'strict' ? 'strict' : 'lenient'
  const fields = Array.isArray(spec.fields) ? spec.fields : []
  extendedFields.value = fields.map((field) => {
    const item = field as Record<string, unknown>
    return {
      label: String(item.label ?? ''),
      type: String(item.type ?? 'text'),
      max_length: typeof item.max_length === 'number' ? item.max_length : null
    }
  })

  const scoring = (task.scoring_config ?? null) as Record<string, unknown> | null
  if (scoring && typeof scoring.strategy === 'string') {
    strategy.value = scoring.strategy
    const rest = { ...scoring }
    delete rest.strategy
    scoringParamsText.value = Object.keys(rest).length ? JSON.stringify(rest, null, 2) : ''
  } else {
    strategy.value = ''
    scoringParamsText.value = ''
  }
}

async function loadStimuli() {
  try {
    stimuli.value = await api.listStimuli(props.subject)
  } catch {
    stimuli.value = []
  }
}

function addExtendedField() {
  extendedFields.value = [...extendedFields.value, { label: '', type: 'text', max_length: null }]
}

function removeExtendedField(index: number) {
  extendedFields.value = extendedFields.value.filter((_, i) => i !== index)
}

async function createStimulus() {
  if (!stimulusContent.value.trim() && !stimulusTitle.value.trim()) {
    errorMessage.value = 'Заполните текст или заголовок условия'
    return
  }
  stimulusSaving.value = true
  errorMessage.value = ''
  try {
    const created = await api.createStimulus({
      subject: props.subject,
      kind: stimulusKind.value,
      title: stimulusTitle.value.trim() || null,
      content: stimulusContent.value
    })
    stimuli.value = [created, ...stimuli.value]
    stimulusId.value = created.id
    stimulusFormOpen.value = false
    stimulusTitle.value = ''
    stimulusContent.value = ''
    toast.add({ title: 'Условие создано', color: 'success' })
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось создать условие')
  } finally {
    stimulusSaving.value = false
  }
}

function pickMedia() {
  fileInput.value?.click()
}

async function onMediaSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) {
    return
  }
  uploading.value = true
  errorMessage.value = ''
  try {
    const asset = await api.uploadMedia(file, props.variantId)
    const url = mediaAbsoluteUrl(asset.id)
    const tag = asset.content_type.startsWith('image/')
      ? `<p><img src="${url}" alt="${asset.filename}" /></p>`
      : `<p><a href="${url}">${asset.filename}</a></p>`
    text.value = text.value ? `${text.value}\n${tag}` : tag
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить файл')
  } finally {
    uploading.value = false
  }
}

function buildAnswerSpec(): Record<string, unknown> | null {
  switch (answerType.value) {
    case 'matching':
      return {
        rows: textToList(rowsText.value),
        options: textToList(optionsText.value),
        key: specKey.value,
        allow_repeats: allowRepeats.value
      }
    case 'gap_table':
      return {
        cells: textToList(cellsText.value),
        options: textToList(optionsText.value),
        key: specKey.value
      }
    case 'sequence_order':
      return { items: textToList(itemsText.value), key: specKey.value }
    case 'multi_select':
      return { options: textToList(optionsText.value), key: specKey.value }
    case 'short_text':
      return { accepted: textToList(acceptedText.value), mode: shortTextMode.value }
    case 'extended':
      return {
        fields: extendedFields.value
          .filter(field => field.label.trim())
          .map(field => ({
            label: field.label.trim(),
            type: field.type,
            ...(field.max_length ? { max_length: field.max_length } : {})
          }))
      }
    default:
      return null
  }
}

function buildScoring(): Record<string, unknown> | null {
  if (!strategy.value) {
    return null
  }
  const config: Record<string, unknown> = { strategy: strategy.value }
  if (scoringParamsText.value.trim()) {
    const extra = JSON.parse(scoringParamsText.value) as Record<string, unknown>
    Object.assign(config, extra)
  }
  return config
}

async function save() {
  errorMessage.value = ''
  let scoringConfig: Record<string, unknown> | null = null
  try {
    scoringConfig = buildScoring()
  } catch {
    errorMessage.value = 'Параметры стратегии должны быть корректным JSON-объектом'
    return
  }

  const answerSpec = buildAnswerSpec()
  saving.value = true
  try {
    if (props.task) {
      await api.updateTask(props.task.task_id, {
        exam_number: examNumber.value,
        part: currentSpec.value?.part,
        max_score: currentSpec.value?.max_score ?? undefined,
        answer_type: answerType.value,
        answer_spec: answerSpec,
        scoring_config: scoringConfig,
        stimulus_id: stimulusId.value || null,
        text: text.value,
        key: key.value,
        comment: comment.value,
        solve_text: solveText.value
      })
      toast.add({ title: 'Задание сохранено', color: 'success' })
    } else {
      await api.addTask(props.variantId, {
        exam_number: examNumber.value,
        answer_type: answerType.value,
        answer_spec: answerSpec,
        scoring_config: scoringConfig,
        stimulus_id: stimulusId.value || null,
        text: text.value,
        key: key.value,
        comment: comment.value || null,
        solve_text: solveText.value || null
      })
      toast.add({ title: 'Задание добавлено', color: 'success' })
    }
    open.value = false
    emit('saved')
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить задание')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Задание' : 'Новое задание'"
    :description="profile ? `Предмет: ${profile.name}` : undefined"
    :ui="{ content: 'sm:max-w-3xl' }"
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

        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <UFormField
            label="Номер задания"
            name="exam_number"
            required
          >
            <USelect
              v-model="examNumber"
              :items="(profile?.tasks ?? []).map(item => ({ label: `№${item.exam_number}`, value: item.exam_number }))"
              :disabled="isEdit"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Тип ответа"
            name="answer_type"
            required
          >
            <USelect
              v-model="answerType"
              :items="allowedTypes.map(value => ({ label: ANSWER_TYPE_LABELS[value] ?? value, value }))"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-if="currentSpec"
          class="flex flex-wrap gap-2 text-xs text-muted"
        >
          <UBadge
            :label="`Часть ${currentSpec.part}`"
            color="neutral"
            variant="subtle"
          />
          <UBadge
            v-if="currentSpec.max_score"
            :label="`Максимум ${currentSpec.max_score} б.`"
            color="neutral"
            variant="subtle"
          />
        </div>

        <UFormField
          label="Текст задания"
          name="text"
          description="HTML разрешён: формулы, таблицы, изображения."
        >
          <UTextarea
            v-model="text"
            :rows="5"
            placeholder="<p>Условие задания…</p>"
            class="w-full"
          />
        </UFormField>

        <div class="flex flex-wrap items-center gap-2">
          <input
            ref="fileInput"
            type="file"
            accept="image/png,image/jpeg,image/svg+xml,image/webp,application/pdf"
            class="hidden"
            @change="onMediaSelected"
          >
          <UButton
            label="Загрузить файл"
            icon="i-lucide-upload"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="uploading"
            @click="pickMedia"
          />
          <span class="text-xs text-muted">Файл встраивается в текст задания.</span>
        </div>

        <!-- Разметка ответа по типу -->
        <div
          v-if="answerType === 'matching'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <UFormField
            label="Строки (по одной на строку)"
            name="rows"
          >
            <UTextarea
              v-model="rowsText"
              :rows="3"
              placeholder="А&#10;Б&#10;В"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Варианты ответа (по одному на строку)"
            name="options"
          >
            <UTextarea
              v-model="optionsText"
              :rows="3"
              placeholder="1&#10;2&#10;3"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Ключ (цифры по строкам)"
            name="spec_key"
          >
            <UInput
              v-model="specKey"
              placeholder="231"
              class="w-full"
            />
          </UFormField>
          <UCheckbox
            v-model="allowRepeats"
            label="Разрешить повторы цифр"
          />
        </div>

        <div
          v-else-if="answerType === 'gap_table'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <UFormField
            label="Пропуски (по одному на строку)"
            name="cells"
          >
            <UTextarea
              v-model="cellsText"
              :rows="3"
              placeholder="1&#10;2&#10;3"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Общий перечень вариантов"
            name="options"
          >
            <UTextarea
              v-model="optionsText"
              :rows="3"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Ключ (цифры по пропускам)"
            name="spec_key"
          >
            <UInput
              v-model="specKey"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-else-if="answerType === 'sequence_order'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <UFormField
            label="Элементы (по одному на строку, в исходном порядке)"
            name="items"
          >
            <UTextarea
              v-model="itemsText"
              :rows="4"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Правильный порядок (цифры)"
            name="spec_key"
          >
            <UInput
              v-model="specKey"
              placeholder="321"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-else-if="answerType === 'multi_select'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <UFormField
            label="Варианты (по одному на строку)"
            name="options"
          >
            <UTextarea
              v-model="optionsText"
              :rows="4"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Правильные варианты (цифры)"
            name="spec_key"
          >
            <UInput
              v-model="specKey"
              placeholder="134"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-else-if="answerType === 'short_text'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <UFormField
            label="Допустимые ответы (по одному на строку)"
            name="accepted"
          >
            <UTextarea
              v-model="acceptedText"
              :rows="3"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Строгость"
            name="mode"
          >
            <USelect
              v-model="shortTextMode"
              :items="[{ label: 'Мягкая (цифрами)', value: 'lenient' }, { label: 'Строгая', value: 'strict' }]"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-else-if="answerType === 'extended'"
          class="space-y-3 rounded-lg border border-default p-4"
        >
          <div class="flex items-center justify-between">
            <p class="text-sm font-medium text-highlighted">
              Подполя развёрнутого ответа
            </p>
            <UButton
              label="Добавить подполе"
              icon="i-lucide-plus"
              color="neutral"
              variant="subtle"
              size="xs"
              @click="addExtendedField"
            />
          </div>
          <div
            v-for="(field, index) in extendedFields"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              v-model="field.label"
              placeholder="Подпись подполя"
              class="flex-1"
            />
            <USelect
              v-model="field.type"
              :items="[{ label: 'Текст', value: 'text' }, { label: 'Список', value: 'list' }, { label: 'Дерево', value: 'tree' }]"
              class="w-36"
            />
            <UButton
              icon="i-lucide-trash"
              color="error"
              variant="ghost"
              size="sm"
              aria-label="Удалить подполе"
              @click="removeExtendedField(index)"
            />
          </div>
          <p
            v-if="!extendedFields.length"
            class="text-xs text-muted"
          >
            Для развёрнутого ответа опишите хотя бы одно подполе.
          </p>
        </div>

        <UFormField
          v-if="answerType !== 'extended'"
          label="Ключ (правильный ответ)"
          name="key"
          description="Для автоматической проверки; для развёрнутого ответа не нужен."
        >
          <UInput
            v-model="key"
            class="w-full"
          />
        </UFormField>

        <!-- Правила проверки -->
        <div class="space-y-3 rounded-lg border border-default p-4">
          <UFormField
            label="Стратегия автопроверки"
            name="strategy"
            description="Если не задана — применяется стратегия по умолчанию для типа ответа."
          >
            <USelect
              v-model="strategy"
              :items="[{ label: 'По умолчанию', value: '' }, ...(profile?.strategies ?? []).map(name => ({ label: STRATEGY_LABELS[name] ?? name, value: name }))]"
              class="w-full"
            />
          </UFormField>
          <UFormField
            v-if="strategy"
            label="Параметры стратегии (JSON)"
            name="scoring_params"
            description="Например: {&quot;errors_to_score&quot;: {&quot;0&quot;: 2, &quot;1&quot;: 1}}"
          >
            <UTextarea
              v-model="scoringParamsText"
              :rows="3"
              class="w-full font-mono"
            />
          </UFormField>
        </div>

        <!-- Общее условие -->
        <div class="space-y-3 rounded-lg border border-default p-4">
          <UFormField
            label="Общее условие (stimulus)"
            name="stimulus_id"
          >
            <USelect
              v-model="stimulusId"
              :items="[{ label: 'Без условия', value: '' }, ...stimuli.map(item => ({ label: item.title || `${item.kind} · ${item.id.slice(0, 8)}`, value: item.id }))]"
              class="w-full"
            />
          </UFormField>
          <UButton
            :label="stimulusFormOpen ? 'Отменить создание условия' : 'Создать новое условие'"
            :icon="stimulusFormOpen ? 'i-lucide-x' : 'i-lucide-plus'"
            color="neutral"
            variant="subtle"
            size="xs"
            @click="stimulusFormOpen = !stimulusFormOpen"
          />
          <div
            v-if="stimulusFormOpen"
            class="space-y-3 rounded-md bg-elevated/50 p-3"
          >
            <USelect
              v-model="stimulusKind"
              :items="[{ label: 'Текст', value: 'text' }, { label: 'Изображение', value: 'image' }, { label: 'Схема', value: 'scheme' }, { label: 'Таблица', value: 'table' }, { label: 'Фрагменты', value: 'fragments' }]"
              class="w-full"
            />
            <UInput
              v-model="stimulusTitle"
              placeholder="Заголовок (необязательно)"
              class="w-full"
            />
            <UTextarea
              v-model="stimulusContent"
              :rows="3"
              placeholder="Текст источника…"
              class="w-full"
            />
            <UButton
              label="Создать условие"
              icon="i-lucide-check"
              color="primary"
              size="sm"
              :loading="stimulusSaving"
              @click="createStimulus"
            />
          </div>
        </div>

        <div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <UFormField
            label="Комментарий"
            name="comment"
          >
            <UInput
              v-model="comment"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Решение"
            name="solve_text"
          >
            <UTextarea
              v-model="solveText"
              :rows="2"
              class="w-full"
            />
          </UFormField>
        </div>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          :label="isEdit ? 'Сохранить' : 'Добавить'"
          icon="i-lucide-check"
          color="primary"
          :loading="saving"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
