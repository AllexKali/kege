<script setup lang="ts">
import type {
  KnowledgeTask,
  RubricCriterion,
  RubricPayload,
  StimulusResponse,
  SubjectProfile,
  SubmissionConfig,
  SubmissionConfigInput,
  TaskFilePreview,
  TaskPreview
} from '~/types/api'
import { defaultScoringConfig } from '~/utils/taskSpec'
import { fileDownloadUrl } from '~/utils/files'
import { shouldShowStimulus, stimulusSelectLabel } from '~/utils/stimulus'
import RichTextEditor from '~/components/RichTextEditor.vue'
import ScoringConfigEditor from '~/components/ScoringConfigEditor.vue'

/**
 * Форма задания конструктора (Этап 2, ТЗ разделы 5, 8): создание и правка.
 *
 * Набор полей зависит от типа ответа (`answer_type`): для «соответствия»,
 * «пропусков», «последовательности», «множественного выбора», «короткого текста»
 * и «развёрнутого ответа» показывается свой редактор разметки (`answer_spec`).
 * Данные профиля предмета (номера, части, баллы, допустимые типы) приходят
 * из backend, чтобы не дублировать структуру экзамена во фронтенде.
 *
 * Компонент отображается на отдельной странице (`/dashboard/task`), а не в
 * модальном окне: рядом с полями показывается предпросмотр «как у ученика»
 * (общая группа, текст задания, виджет ответа). Форма работает в двух режимах
 * (ТЗ, раздел 8): внутри варианта (`variantId` задан — задание сразу попадает
 * в вариант) и в базе знаний (`variantId` пуст — задание сохраняется отдельно
 * и лишь потом попадает в варианты).
 */
const props = defineProps<{
  /** Вариант, в который добавляется задание; null/undefined — база знаний. */
  variantId?: number | null
  subject: string
  profile: SubjectProfile | null
  task: TaskPreview | KnowledgeTask | null
  /** Предзаполнить номер задания (быстрое создание из состава группы). */
  initialExamNumber?: number | null
  /** Предзаполнить группу номеров (stimulus) при создании. */
  initialStimulusId?: string | null
  freeResponse?: boolean
}>()

const emit = defineEmits<{
  saved: []
  cancel: []
}>()

const api = useConstructorApi()
const knowledgeApi = useKnowledgeApi()
const router = useRouter()
const toast = useToast()
const { user, isAdmin } = useAuth()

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

const saving = ref(false)
const errorMessage = ref('')

// --- основные поля задания
const examNumber = ref<number>(1)
const freeTaskNumber = ref<number | null>(null)
const freeTaskPart = ref(1)
const freeTaskMaxScore = ref(1)
const answerType = ref('text')
const text = ref('')
const key = ref('')
const comment = ref('')
const solveText = ref('')

// --- дополнительные каналы сдачи (docs/student-submissions.md)
const submissionEnabled = ref(false)
const submissionCommentEnabled = ref(false)
const submissionCommentPrompt = ref('Комментарий или вопрос преподавателю')
const submissionFilesEnabled = ref(false)
const submissionFilesMaxCount = ref(5)
const submissionCodeEnabled = ref(false)
const submissionCodeLanguage = ref('python')
const submissionReviewPolicy = ref<'auto' | 'advisory' | 'manual'>('auto')

// --- разметка ответа
const rowsText = ref('')
const optionsText = ref('')
const cellsText = ref('')
const itemsText = ref('')
const extendedFields = ref<Array<{ label: string, type: string, max_length: number | null }>>([])

// --- правила проверки (для заданий без шаблона предмета)
const scoringConfig = ref<Record<string, unknown> | null>(null)

// --- вложения задания (загружаются в собственное хранилище)
const attachments = ref<TaskFilePreview[]>([])
const pendingAttachments = ref<File[]>([])
const attachmentInput = ref<HTMLInputElement | null>(null)
const uploadingAttachment = ref(false)
const ATTACHMENT_ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp,.svg,.txt,.csv,.rtf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.odt,.ods,.zip,.gz'

// --- группа номеров (общее условие, stimulus)
const stimuli = ref<StimulusResponse[]>([])
const stimulusId = ref<string>('')
// «Без группы» не может иметь пустой value (USelect Nuxt UI v3) — сентинел.
const NO_STIMULUS = '__none__'
const stimulusSelect = computed<string>({
  get: () => stimulusId.value || NO_STIMULUS,
  set: (value) => {
    stimulusId.value = value === NO_STIMULUS ? '' : value
  }
})

/** Подпись группы для селекта: «№19–21», иначе заголовок. */
function stimulusOptionLabel(item: StimulusResponse): string {
  return stimulusSelectLabel(item)
}

const stimulusItems = computed(() => [
  { label: 'Без группы', value: NO_STIMULUS },
  ...stimuli.value.map(item => ({
    label: item.numbers
      ? `${stimulusOptionLabel(item)}${item.title ? ` — ${item.title}` : ''}`
      : stimulusOptionLabel(item),
    value: item.id
  }))
])

// --- предпросмотр «как у ученика» (справа от формы)
/** Демонстрационный ответ: в предпросмотре никуда не сохраняется. */
const previewAnswer = ref('')

/** Текущее общее условие (группа), выбранное в форме. */
const previewStimulus = computed<StimulusResponse | null>(
  () => stimuli.value.find(item => item.id === stimulusId.value) ?? null
)

/** Подпись группы для бейджа: сохранённая метка, иначе метка профиля. */
const previewGroupLabel = computed(
  () => previewStimulus.value?.numbers?.trim() || currentSpec.value?.group || ''
)

// --- медиа
const fileInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)

// --- рубрика проверки Части 2 (ТЗ, раздел 9.2)
interface RubricElementForm {
  label: string
  acceptedText: string
}
interface RubricScaleRow {
  count: number
  points: number
}
interface RubricCriterionForm {
  code: string
  title: string
  maxPoints: number
  mode: 'checklist' | 'deduction'
  elements: RubricElementForm[]
  scaleRows: RubricScaleRow[]
  cancelOnWrong: boolean
  penaltyWrongExtra: number | null
  penaltyWrongExtraMax: number | null
  penaltyThreshold: number | null
  notes: string
}

const rubricReference = ref('')
const rubricGuidance = ref('')
const rubricReasons = ref<string[]>([])
const rubricCriteria = ref<RubricCriterionForm[]>([])
// Фактический максимум задания (из рубрики), приоритетнее значения профиля.
const rubricTaskMaxScore = ref<number | null>(null)

const isEdit = computed(() => !!props.task)

const currentSpec = computed(
  () => props.profile?.tasks.find(item => item.exam_number === examNumber.value) ?? null
)

const allowedTypes = computed(
  () => props.freeResponse
    ? ['text', 'table', 'matching', 'gap_table', 'sequence_order', 'multi_select', 'short_text', 'extended']
    : currentSpec.value?.answer_types ?? props.profile?.answer_types ?? []
)

/**
 * Типы ответа для выбора. `gap_table` — устаревший алиас «соответствия» (тот
 * же виджет и проверка): новым заданиям он не предлагается, но уже созданные
 * открываются и редактируются без потери типа.
 */
const answerTypeOptions = computed(() => {
  return allowedTypes.value
    // ``gap_table`` пока скрыт в экзаменационных профилях, но для задания
    // без шаблона доступен наравне с остальными типами ответа.
    .filter(value => props.freeResponse || value !== 'gap_table' || answerType.value === 'gap_table')
    .map(value => ({ label: ANSWER_TYPE_LABELS[value] ?? value, value }))
})

/**
 * Форма ключа таблицы (информатика 25–27). Когда задание ждёт табличный ответ,
 * учитель заполняет его той же таблицей, что и ученик, а не строкой.
 */
const keyTableConfig = computed(() => {
  if (answerType.value !== 'text' && answerType.value !== 'table') {
    return null
  }
  return answerTableConfig(examNumber.value)
})

watch(examNumber, () => {
  if (allowedTypes.value.length && !allowedTypes.value.includes(answerType.value)) {
    answerType.value = allowedTypes.value[0] ?? 'text'
  }
})

// Для задания без шаблона предмета правила проверки редактируются вручную.
// Смена типа ответа сбрасывает их на безопасный пресет, чтобы не оставить
// конфигурацию от другого виджета. ``flush: 'sync'`` важен: при заполнении
// формы из сохранённого задания мы затем перезаписываем конфиг из БД.
watch(answerType, (value) => {
  if (props.freeResponse) {
    scoringConfig.value = defaultScoringConfig(value, freeTaskMaxScore.value)
  }
}, { flush: 'sync' })

onMounted(async () => {
  errorMessage.value = ''

  if (props.task) {
    fillFromTask(props.task)
  } else {
    fillDefaults()
  }

  await loadStimuli()

  // Рубрику тянем только для уже развёрнутого задания: для другого типа
  // endpoint вернёт 422, а у нового задания id ещё нет.
  if (props.task?.answer_type === 'extended') {
    await loadRubric(props.task.task_id)
  }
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
  examNumber.value = props.initialExamNumber ?? props.profile?.tasks[0]?.exam_number ?? 1
  freeTaskNumber.value = null
  freeTaskPart.value = 1
  freeTaskMaxScore.value = 1
  answerType.value = allowedTypes.value[0] ?? 'text'
  text.value = ''
  key.value = ''
  comment.value = ''
  solveText.value = ''
  rowsText.value = ''
  optionsText.value = ''
  cellsText.value = ''
  itemsText.value = ''
  extendedFields.value = []
  scoringConfig.value = props.freeResponse
    ? defaultScoringConfig(answerType.value, freeTaskMaxScore.value)
    : null
  attachments.value = []
  pendingAttachments.value = []
  fillSubmissionConfig(null)
  // Быстрое создание из группы: сразу подставляем её общее условие.
  stimulusId.value = props.initialStimulusId ?? ''
  resetRubric()
}

/** Сбрасывает редактор рубрики (заполняется отдельно после открытия окна). */
function resetRubric() {
  rubricReference.value = ''
  rubricGuidance.value = ''
  rubricReasons.value = []
  rubricCriteria.value = []
  rubricTaskMaxScore.value = null
}

/** Заполняет настройки дополнительных каналов из сохранённого задания. */
function fillSubmissionConfig(config: SubmissionConfigInput | null | undefined): void {
  const comment = config?.comment
  const files = config?.files
  const code = config?.code
  submissionEnabled.value = Boolean(comment?.enabled || files?.enabled || code?.enabled)
  submissionCommentEnabled.value = Boolean(comment?.enabled)
  submissionCommentPrompt.value = comment?.prompt || 'Комментарий или вопрос преподавателю'
  submissionFilesEnabled.value = Boolean(files?.enabled)
  submissionFilesMaxCount.value = files?.max_count ?? 5
  submissionCodeEnabled.value = Boolean(code?.enabled)
  submissionCodeLanguage.value = code?.language || 'python'
  submissionReviewPolicy.value = config?.review_policy ?? 'auto'
}

/** Конфиг для backend; null означает «без дополнительных каналов». */
function buildSubmissionConfig(): SubmissionConfig | null {
  if (!submissionEnabled.value) {
    return null
  }
  return {
    review_policy: submissionReviewPolicy.value,
    comment: {
      enabled: submissionCommentEnabled.value,
      required: false,
      max_length: 2000,
      prompt: submissionCommentEnabled.value ? submissionCommentPrompt.value : ''
    },
    files: {
      enabled: submissionFilesEnabled.value,
      required: false,
      max_count: submissionFilesMaxCount.value,
      // Сервер разрешает файл до 20 МБ; 0 не проходит валидацию (minimum=1).
      max_bytes: 20 * 1024 * 1024,
      allowed_types: [],
      allowed_extensions: []
    },
    code: {
      enabled: submissionCodeEnabled.value,
      required: false,
      language: submissionCodeLanguage.value,
      starter_code: '',
      max_bytes: 131072,
      mode: 'manual'
    }
  }
}

function fillFromTask(task: TaskPreview | KnowledgeTask) {
  examNumber.value = task.exam_number ?? props.profile?.tasks[0]?.exam_number ?? 1
  freeTaskNumber.value = task.exam_number ?? null
  freeTaskPart.value = task.part ?? 1
  freeTaskMaxScore.value = task.max_score ?? 1
  answerType.value = task.answer_type ?? allowedTypes.value[0] ?? 'text'
  text.value = task.text ?? ''
  key.value = task.key ?? ''
  comment.value = task.comment ?? ''
  solveText.value = task.solve_text ?? ''
  stimulusId.value = task.stimulus_id ?? ''

  const spec = (task.answer_spec ?? {}) as Record<string, unknown>
  rowsText.value = listToText(spec.rows)
  optionsText.value = listToText(spec.options)
  cellsText.value = listToText(spec.cells)
  itemsText.value = listToText(spec.items)
  const fields = Array.isArray(spec.fields) ? spec.fields : []
  extendedFields.value = fields.map((field) => {
    const item = field as Record<string, unknown>
    return {
      label: String(item.label ?? ''),
      type: String(item.type ?? 'text'),
      max_length: typeof item.max_length === 'number' ? item.max_length : null
    }
  })
  scoringConfig.value = props.freeResponse
    ? (task.scoring_config ?? defaultScoringConfig(answerType.value, freeTaskMaxScore.value))
    : null
  fillSubmissionConfig(task.submission_config)
  attachments.value = [...(task.files ?? [])]
  pendingAttachments.value = []
  resetRubric()
}

async function loadStimuli() {
  try {
    const all = await api.listStimuli(props.subject)
    // Привязать задание можно только к своей группе (ТЗ, раздел 8):
    // администратор видит все, учитель — свои. Чужие группы в выпадающем
    // списке не предлагаем, чтобы не ловить 403 при сохранении.
    stimuli.value = isAdmin.value
      ? all
      : all.filter(item => item.author_id === user.value?.id)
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

// ---------------------------------------------------- рубрика Части 2

function emptyCriterion(): RubricCriterionForm {
  return {
    code: '',
    title: '',
    maxPoints: 0,
    mode: 'checklist',
    elements: [],
    scaleRows: [],
    cancelOnWrong: false,
    penaltyWrongExtra: null,
    penaltyWrongExtraMax: null,
    penaltyThreshold: null,
    notes: ''
  }
}

function addRubricCriterion() {
  rubricCriteria.value = [...rubricCriteria.value, emptyCriterion()]
}

function removeRubricCriterion(index: number) {
  rubricCriteria.value = rubricCriteria.value.filter((_, i) => i !== index)
}

function addRubricElement(ci: number) {
  rubricCriteria.value[ci]?.elements.push({ label: '', acceptedText: '' })
}

function removeRubricElement(ci: number, ei: number) {
  rubricCriteria.value[ci]?.elements.splice(ei, 1)
}

function addRubricScaleRow(ci: number) {
  rubricCriteria.value[ci]?.scaleRows.push({ count: 0, points: 0 })
}

function removeRubricScaleRow(ci: number, ri: number) {
  rubricCriteria.value[ci]?.scaleRows.splice(ri, 1)
}

function addRubricReason() {
  rubricReasons.value = [...rubricReasons.value, '']
}

function removeRubricReason(index: number) {
  rubricReasons.value = rubricReasons.value.filter((_, i) => i !== index)
}

async function loadRubric(taskId: string) {
  try {
    const data = await api.getRubric(taskId)
    rubricReference.value = data.reference_answer ?? ''
    rubricGuidance.value = data.guidance ?? ''
    rubricReasons.value = [...(data.typical_reasons ?? [])]
    rubricTaskMaxScore.value = data.max_score ?? null
    rubricCriteria.value = (data.criteria ?? []).map((criterion) => {
      const penalty = (criterion.penalty ?? {}) as Record<string, unknown>
      return {
        code: criterion.code ?? '',
        title: criterion.title,
        maxPoints: criterion.max_points,
        mode: criterion.mode,
        elements: (criterion.elements ?? []).map(element => ({
          label: element.label,
          acceptedText: (element.accepted ?? []).join('\n')
        })),
        scaleRows: Object.entries(criterion.scale ?? {}).map(([count, points]) => ({
          count: Number(count),
          points: Number(points)
        })),
        cancelOnWrong: Boolean(criterion.cancel_on_wrong),
        penaltyWrongExtra: typeof penalty.wrong_extra === 'number' ? penalty.wrong_extra : null,
        penaltyWrongExtraMax: typeof penalty.wrong_extra_max === 'number' ? penalty.wrong_extra_max : null,
        penaltyThreshold: typeof penalty.threshold === 'number' ? penalty.threshold : null,
        notes: criterion.notes ?? ''
      }
    })
  } catch (err) {
    rubricCriteria.value = []
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить рубрику')
  }
}

const rubricRequiredTotal = computed(
  () => props.freeResponse
    ? freeTaskMaxScore.value
    : rubricTaskMaxScore.value ?? currentSpec.value?.max_score ?? null
)

/** Заполненные критерии (без пустых строк-заготовок). */
const rubricFilledCriteria = computed(() => rubricCriteria.value.filter(c => c.title.trim()))

const rubricTotal = computed(
  () => rubricFilledCriteria.value.reduce((sum, c) => sum + (Number(c.maxPoints) || 0), 0)
)

const rubricSumMismatch = computed(() => {
  const required = rubricRequiredTotal.value
  if (required == null || !rubricFilledCriteria.value.length) {
    return false
  }
  return Math.abs(rubricTotal.value - required) > 1e-6
})

function buildRubricPayload(): RubricPayload {
  return {
    reference_answer: rubricReference.value.trim() || null,
    guidance: rubricGuidance.value.trim() || null,
    typical_reasons: rubricReasons.value.map(reason => reason.trim()).filter(Boolean),
    criteria: rubricFilledCriteria.value.map((criterion): RubricCriterion => {
      const scale: Record<string, number> = {}
      if (criterion.mode === 'checklist') {
        for (const row of criterion.scaleRows) {
          scale[String(Math.max(0, Math.trunc(Number(row.count) || 0)))] = Number(row.points) || 0
        }
      }
      const penalty: Record<string, number> = {}
      if (criterion.mode === 'deduction') {
        if (criterion.penaltyWrongExtra != null) {
          penalty.wrong_extra = Number(criterion.penaltyWrongExtra)
        }
        if (criterion.penaltyWrongExtraMax != null) {
          penalty.wrong_extra_max = Number(criterion.penaltyWrongExtraMax)
        }
        if (criterion.penaltyThreshold != null) {
          penalty.threshold = Number(criterion.penaltyThreshold)
        }
      }
      return {
        code: criterion.code.trim() || null,
        title: criterion.title.trim(),
        max_points: Number(criterion.maxPoints) || 0,
        mode: criterion.mode,
        elements: criterion.mode === 'checklist'
          ? criterion.elements
              .filter(element => element.label.trim())
              .map(element => ({
                label: element.label.trim(),
                accepted: element.acceptedText.split(/[\n;]/).map(item => item.trim()).filter(Boolean)
              }))
          : [],
        scale,
        cancel_on_wrong: criterion.mode === 'checklist' ? criterion.cancelOnWrong : false,
        penalty: criterion.mode === 'deduction' && Object.keys(penalty).length ? penalty : null,
        notes: criterion.notes.trim() || null
      }
    })
  }
}

/** Клиентская проверка рубрики до сохранения: понятные сообщения без похода на сервер. */
function validateRubricForm(): string {
  if (!rubricFilledCriteria.value.length) {
    return 'Для развёрнутого ответа добавьте хотя бы один критерий рубрики'
  }
  for (const criterion of rubricFilledCriteria.value) {
    const label = criterion.code.trim() || criterion.title.trim()
    if (!(Number(criterion.maxPoints) > 0)) {
      return `Критерий «${label}»: укажите максимум баллов больше нуля`
    }
    if (criterion.mode === 'checklist') {
      if (!criterion.elements.some(element => element.label.trim())) {
        return `Критерий «${label}»: добавьте элементы эталона`
      }
      if (!criterion.scaleRows.length) {
        return `Критерий «${label}»: задайте шкалу баллов`
      }
      if (criterion.scaleRows.some(row => (Number(row.points) || 0) > (Number(criterion.maxPoints) || 0))) {
        return `Критерий «${label}»: баллы шкалы превышают максимум критерия`
      }
    }
  }
  if (rubricSumMismatch.value) {
    return `Сумма баллов критериев (${rubricTotal.value}) должна совпадать с максимумом задания (${rubricRequiredTotal.value})`
  }
  return ''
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
    const asset = await api.uploadMedia(file, props.variantId ?? undefined)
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

function pickAttachment() {
  attachmentInput.value?.click()
}

async function onAttachmentSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) {
    return
  }
  // У нового задания ещё нет id — файл загрузим сразу после сохранения.
  if (!props.task) {
    pendingAttachments.value = [...pendingAttachments.value, file]
    return
  }
  uploadingAttachment.value = true
  errorMessage.value = ''
  try {
    const saved = await api.uploadTaskFile(props.task.task_id, file)
    attachments.value = [...attachments.value, saved]
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось прикрепить файл')
  } finally {
    uploadingAttachment.value = false
  }
}

function removePendingAttachment(index: number) {
  pendingAttachments.value = pendingAttachments.value.filter((_, i) => i !== index)
}

async function removeSavedAttachment(file: TaskFilePreview) {
  if (!props.task) {
    return
  }
  errorMessage.value = ''
  try {
    await api.deleteTaskFile(props.task.task_id, file.id)
    attachments.value = attachments.value.filter(item => item.id !== file.id)
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось удалить файл')
  }
}

async function uploadPendingAttachments(taskId: string) {
  const errors: string[] = []
  for (const file of pendingAttachments.value) {
    try {
      const saved = await api.uploadTaskFile(taskId, file)
      attachments.value = [...attachments.value, saved]
    } catch (err) {
      errors.push(`${file.name}: ${apiErrorMessage(err, 'ошибка загрузки')}`)
    }
  }
  pendingAttachments.value = []
  return errors
}

function buildAnswerSpec(): Record<string, unknown> | null {
  switch (answerType.value) {
    case 'matching':
      return {
        rows: textToList(rowsText.value),
        options: textToList(optionsText.value)
      }
    case 'gap_table':
      return {
        cells: textToList(cellsText.value),
        options: textToList(optionsText.value)
      }
    case 'sequence_order':
      return { items: textToList(itemsText.value) }
    case 'multi_select':
      return { options: textToList(optionsText.value) }
    case 'short_text':
      // Допустимые ответы перечисляются в ключе задания через «;».
      return null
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

/** Разметка ответа в том виде, как её увидит ученик (из текущих полей формы). */
const previewAnswerSpec = computed<Record<string, unknown> | null>(() => buildAnswerSpec())

/**
 * Конфигурация проверки. Для заданий без шаблона предмета преподаватель
 * настраивает стратегию вручную (``ScoringConfigEditor``); для заданий
 * экзаменационного профиля остаётся готовый пресет по типу ответа.
 */
function buildScoring(): Record<string, unknown> | null {
  if (props.freeResponse) {
    return scoringConfig.value
  }
  return defaultScoringConfig(answerType.value, currentSpec.value?.max_score ?? null)
}

async function save() {
  errorMessage.value = ''
  if (props.freeResponse && (!(Number(freeTaskMaxScore.value) > 0) || !Number.isFinite(Number(freeTaskMaxScore.value)))) {
    errorMessage.value = 'Укажите максимальный балл больше нуля'
    return
  }
  if (props.freeResponse && freeTaskNumber.value != null && (!Number.isInteger(Number(freeTaskNumber.value)) || Number(freeTaskNumber.value) < 1)) {
    errorMessage.value = 'Номер задания должен быть целым числом больше нуля'
    return
  }
  const scoringConfig = buildScoring()

  if (answerType.value === 'extended') {
    const rubricError = validateRubricForm()
    if (rubricError) {
      errorMessage.value = rubricError
      return
    }
  }

  const answerSpec = buildAnswerSpec()
  const submissionConfig = buildSubmissionConfig()
  saving.value = true
  try {
    let savedTaskId: string
    if (props.task) {
      savedTaskId = props.task.task_id
      await api.updateTask(savedTaskId, {
        exam_number: props.freeResponse ? freeTaskNumber.value ?? undefined : examNumber.value,
        part: props.freeResponse ? freeTaskPart.value : currentSpec.value?.part,
        max_score: props.freeResponse ? freeTaskMaxScore.value : currentSpec.value?.max_score ?? undefined,
        answer_type: answerType.value,
        answer_spec: answerSpec,
        scoring_config: scoringConfig,
        submission_config: submissionConfig,
        stimulus_id: stimulusId.value || null,
        text: text.value,
        key: key.value,
        comment: comment.value,
        solve_text: solveText.value
      })
    } else if (props.variantId) {
      const created = await api.addTask(props.variantId, {
        exam_number: examNumber.value,
        answer_type: answerType.value,
        answer_spec: answerSpec,
        scoring_config: scoringConfig,
        submission_config: submissionConfig,
        stimulus_id: stimulusId.value || null,
        text: text.value,
        key: key.value,
        comment: comment.value || null,
        solve_text: solveText.value || null
      })
      savedTaskId = created.id
    } else {
      // Режим базы знаний: задание сохраняется независимо от варианта.
      const created = await knowledgeApi.createTask({
        subject: props.subject,
        exam_number: props.freeResponse ? freeTaskNumber.value ?? undefined : examNumber.value,
        is_free_response: props.freeResponse ?? false,
        part: props.freeResponse ? freeTaskPart.value : undefined,
        max_score: props.freeResponse ? freeTaskMaxScore.value : undefined,
        answer_type: answerType.value,
        answer_spec: answerSpec,
        scoring_config: scoringConfig,
        submission_config: submissionConfig,
        stimulus_id: stimulusId.value || null,
        text: text.value,
        key: key.value,
        comment: comment.value || null,
        solve_text: solveText.value || null
      })
      savedTaskId = created.task_id
    }

    // Файлы, выбранные до первого сохранения, загружаем после появления id.
    const attachmentErrors = pendingAttachments.value.length
      ? await uploadPendingAttachments(savedTaskId)
      : []
    if (attachmentErrors.length) {
      toast.add({
        title: 'Задание сохранено',
        description: `Не удалось прикрепить файлы: ${attachmentErrors.join('; ')}`,
        color: 'warning'
      })
    }

    if (answerType.value === 'extended') {
      try {
        await api.saveRubric(savedTaskId, buildRubricPayload())
      } catch (err) {
        // Задание уже сохранено — не создаём дубликат: сообщаем, что рубрику
        // нужно поправить отдельно, и всё равно уходим к списку.
        toast.add({
          title: props.task ? 'Задание сохранено' : 'Задание добавлено',
          description: apiErrorMessage(err, 'Не удалось сохранить рубрику'),
          color: 'warning'
        })
        emit('saved')
        return
      }
    }

    toast.add({ title: props.task ? 'Задание сохранено' : 'Задание добавлено', color: 'success' })
    emit('saved')
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить задание')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
    <!-- Форма задания -->
    <UCard>
      <template #header>
        <div class="flex items-center justify-between gap-2">
          <h2 class="text-base font-semibold text-highlighted">
            {{ isEdit ? 'Параметры задания' : 'Новое задание' }}
          </h2>
        </div>
      </template>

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
            :required="!freeResponse"
          >
            <UInput
              v-if="freeResponse"
              v-model.number="freeTaskNumber"
              type="number"
              min="1"
              placeholder="Автоматически"
              class="w-full"
            />
            <USelect
              v-else
              v-model="examNumber"
              :items="(profile?.tasks ?? []).map(item => ({ label: `№${item.exam_number}`, value: item.exam_number }))"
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
              :items="answerTypeOptions"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-if="freeResponse"
          class="grid grid-cols-1 gap-4 sm:grid-cols-2"
        >
          <UFormField
            label="Часть экзамена"
            name="part"
            required
          >
            <USelect
              v-model="freeTaskPart"
              :items="[{ label: 'Часть 1 — автоматическая проверка', value: 1 }, { label: 'Часть 2 — проверка по критериям', value: 2 }]"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Максимальный балл"
            name="max_score"
            required
          >
            <UInput
              v-model.number="freeTaskMaxScore"
              type="number"
              min="0.1"
              step="0.1"
              class="w-full"
            />
          </UFormField>
        </div>

        <div
          v-if="currentSpec && !freeResponse"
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
          <RichTextEditor
            v-model="text"
            placeholder="Условие задания…"
            :variant-id="variantId"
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
            label="Вставить файл в текст"
            icon="i-lucide-upload"
            color="neutral"
            variant="subtle"
            size="sm"
            :loading="uploading"
            @click="pickMedia"
          />
          <span class="text-xs text-muted">Изображение или PDF появится внутри условия.</span>
        </div>

        <!-- Вложения задания: отдельные файлы, которые ученик скачивает -->
        <div class="space-y-3 rounded-lg border border-default p-4">
          <div class="flex flex-wrap items-start justify-between gap-2">
            <div>
              <p class="text-sm font-medium text-highlighted">
                Файлы задания
              </p>
              <p class="mt-1 text-xs text-muted">
                Документы, таблицы, архивы и изображения. Ученик увидит их рядом с заданием и в архиве варианта.
              </p>
            </div>
            <input
              ref="attachmentInput"
              type="file"
              :accept="ATTACHMENT_ACCEPT"
              class="hidden"
              @change="onAttachmentSelected"
            >
            <UButton
              label="Прикрепить файл"
              icon="i-lucide-paperclip"
              color="neutral"
              variant="subtle"
              size="sm"
              :loading="uploadingAttachment"
              @click="pickAttachment"
            />
          </div>

          <div
            v-if="attachments.length || pendingAttachments.length"
            class="space-y-2"
          >
            <div
              v-for="file in attachments"
              :key="file.id"
              class="flex items-center gap-2 rounded-md border border-default px-3 py-2"
            >
              <UIcon
                name="i-lucide-file"
                class="size-4 shrink-0 text-muted"
              />
              <a
                :href="fileDownloadUrl(file.id)"
                target="_blank"
                rel="noopener"
                class="min-w-0 flex-1 truncate text-sm text-primary hover:underline"
              >
                {{ file.name }}
              </a>
              <UButton
                icon="i-lucide-trash-2"
                color="error"
                variant="ghost"
                size="sm"
                aria-label="Удалить файл"
                @click="removeSavedAttachment(file)"
              />
            </div>
            <div
              v-for="(file, index) in pendingAttachments"
              :key="`${file.name}:${index}`"
              class="flex items-center gap-2 rounded-md border border-dashed border-default px-3 py-2"
            >
              <UIcon
                name="i-lucide-clock"
                class="size-4 shrink-0 text-muted"
              />
              <span class="min-w-0 flex-1 truncate text-sm text-toned">{{ file.name }}</span>
              <UBadge
                label="загрузится после сохранения"
                color="neutral"
                variant="subtle"
                size="sm"
              />
              <UButton
                icon="i-lucide-x"
                color="neutral"
                variant="ghost"
                size="sm"
                aria-label="Убрать файл"
                @click="removePendingAttachment(index)"
              />
            </div>
          </div>
          <p
            v-else
            class="text-xs text-muted"
          >
            Файлов пока нет.
          </p>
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
          <p class="text-xs text-muted">
            Правильный ответ вводится ниже, в поле «Ключ (правильный ответ)» — цифры по строкам (например, 23).
          </p>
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
          <p class="text-xs text-muted">
            Правильный ответ вводится ниже, в поле «Ключ (правильный ответ)» — цифры по пропускам.
          </p>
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
          <p class="text-xs text-muted">
            Правильный ответ вводится ниже, в поле «Ключ (правильный ответ)» — порядок цифр (например, 312).
          </p>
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
          <p class="text-xs text-muted">
            Правильный ответ вводится ниже, в поле «Ключ (правильный ответ)» — цифры верных вариантов (например, 13).
          </p>
        </div>

        <p
          v-else-if="answerType === 'short_text'"
          class="text-xs text-muted"
        >
          Допустимые формулировки перечислите в поле «Ключ» через «;» — например, «Неман; Немана».
        </p>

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

        <!-- Рубрика проверки Части 2 -->
        <div
          v-if="answerType === 'extended'"
          class="space-y-4 rounded-lg border border-default p-4"
        >
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="text-sm font-medium text-highlighted">
              Рубрика проверки
            </p>
            <UBadge
              v-if="rubricRequiredTotal != null"
              :label="`Сумма баллов критериев = ${rubricRequiredTotal} б.`"
              :color="rubricSumMismatch ? 'warning' : 'neutral'"
              variant="subtle"
            />
          </div>
          <p class="text-xs text-muted">
            Критерии проверяет преподаватель. Ученику они не показываются.
          </p>

          <UFormField
            label="Эталонный ответ"
            name="rubric_reference"
          >
            <RichTextEditor
              v-model="rubricReference"
              placeholder="Эталонный ответ…"
              class="w-full"
            />
          </UFormField>

          <UFormField
            label="Указания по оцениванию"
            name="rubric_guidance"
          >
            <RichTextEditor
              v-model="rubricGuidance"
              placeholder="Указания по оцениванию…"
              class="w-full"
            />
          </UFormField>

          <div class="space-y-2">
            <div class="flex items-center justify-between">
              <p class="text-xs font-medium text-highlighted">
                Типовые причины снятия баллов
              </p>
              <UButton
                label="Добавить"
                icon="i-lucide-plus"
                color="neutral"
                variant="subtle"
                size="xs"
                @click="addRubricReason"
              />
            </div>
            <div
              v-for="(reason, index) in rubricReasons"
              :key="index"
              class="flex items-center gap-2"
            >
              <UInput
                v-model="rubricReasons[index]"
                placeholder="Например: неточность в факте"
                class="flex-1"
              />
              <UButton
                icon="i-lucide-trash"
                color="error"
                variant="ghost"
                size="sm"
                aria-label="Удалить причину"
                @click="removeRubricReason(index)"
              />
            </div>
          </div>

          <div class="space-y-3">
            <div class="flex items-center justify-between">
              <p class="text-xs font-medium text-highlighted">
                Критерии
              </p>
              <UButton
                label="Добавить критерий"
                icon="i-lucide-plus"
                color="neutral"
                variant="subtle"
                size="xs"
                @click="addRubricCriterion"
              />
            </div>

            <div
              v-for="(criterion, ci) in rubricCriteria"
              :key="ci"
              class="space-y-3 rounded-md border border-default p-3"
            >
              <div class="grid grid-cols-1 gap-2 sm:grid-cols-4">
                <UInput
                  v-model="criterion.code"
                  placeholder="Код (24.1)"
                />
                <UInput
                  v-model="criterion.title"
                  placeholder="Название критерия"
                  class="sm:col-span-2"
                />
                <UInput
                  v-model.number="criterion.maxPoints"
                  type="number"
                  min="0"
                  step="0.5"
                  placeholder="Макс. баллов"
                />
              </div>

              <div class="flex flex-wrap items-center gap-3">
                <USelect
                  v-model="criterion.mode"
                  :items="[{ label: 'Отметки элементов (checklist)', value: 'checklist' }, { label: 'Снятие баллов (deduction)', value: 'deduction' }]"
                  class="w-64"
                />
                <UCheckbox
                  v-if="criterion.mode === 'checklist'"
                  v-model="criterion.cancelOnWrong"
                  label="Не засчитывать при неверной позиции"
                />
                <UButton
                  icon="i-lucide-trash"
                  color="error"
                  variant="ghost"
                  size="sm"
                  class="ml-auto"
                  aria-label="Удалить критерий"
                  @click="removeRubricCriterion(ci)"
                />
              </div>

              <template v-if="criterion.mode === 'checklist'">
                <div class="space-y-2">
                  <div class="flex items-center justify-between">
                    <p class="text-xs font-medium">
                      Элементы эталона
                    </p>
                    <UButton
                      label="Добавить элемент"
                      icon="i-lucide-plus"
                      color="neutral"
                      variant="subtle"
                      size="xs"
                      @click="addRubricElement(ci)"
                    />
                  </div>
                  <div
                    v-for="(element, ei) in criterion.elements"
                    :key="ei"
                    class="flex items-center gap-2"
                  >
                    <UInput
                      v-model="element.label"
                      placeholder="Элемент эталона"
                      class="flex-1"
                    />
                    <UInput
                      v-model="element.acceptedText"
                      placeholder="Синонимы (с новой строки)"
                      class="flex-1"
                    />
                    <UButton
                      icon="i-lucide-trash"
                      color="error"
                      variant="ghost"
                      size="sm"
                      aria-label="Удалить элемент"
                      @click="removeRubricElement(ci, ei)"
                    />
                  </div>
                </div>

                <div class="space-y-2">
                  <div class="flex items-center justify-between">
                    <p class="text-xs font-medium">
                      Шкала: верных элементов → баллы
                    </p>
                    <UButton
                      label="Добавить строку"
                      icon="i-lucide-plus"
                      color="neutral"
                      variant="subtle"
                      size="xs"
                      @click="addRubricScaleRow(ci)"
                    />
                  </div>
                  <div
                    v-for="(row, ri) in criterion.scaleRows"
                    :key="ri"
                    class="flex items-center gap-2"
                  >
                    <UInput
                      v-model.number="row.count"
                      type="number"
                      min="0"
                      placeholder="Верных"
                      class="w-28"
                    />
                    <UIcon
                      name="i-lucide-arrow-right"
                      class="size-4 text-muted"
                    />
                    <UInput
                      v-model.number="row.points"
                      type="number"
                      min="0"
                      step="0.5"
                      placeholder="Баллы"
                      class="w-28"
                    />
                    <UButton
                      icon="i-lucide-trash"
                      color="error"
                      variant="ghost"
                      size="sm"
                      aria-label="Удалить строку шкалы"
                      @click="removeRubricScaleRow(ci, ri)"
                    />
                  </div>
                </div>
              </template>

              <div
                v-else
                class="grid grid-cols-1 gap-2 sm:grid-cols-3"
              >
                <UFormField label="Штраф за лишнее">
                  <UInput
                    v-model.number="criterion.penaltyWrongExtra"
                    type="number"
                    step="0.5"
                    class="w-full"
                  />
                </UFormField>
                <UFormField label="Макс. штраф">
                  <UInput
                    v-model.number="criterion.penaltyWrongExtraMax"
                    type="number"
                    step="0.5"
                    class="w-full"
                  />
                </UFormField>
                <UFormField label="Порог замечаний">
                  <UInput
                    v-model.number="criterion.penaltyThreshold"
                    type="number"
                    min="0"
                    class="w-full"
                  />
                </UFormField>
              </div>

              <UFormField label="Пояснение для эксперта">
                <RichTextEditor
                  v-model="criterion.notes"
                  placeholder="Пояснение для эксперта…"
                  class="w-full"
                />
              </UFormField>
            </div>

            <p
              v-if="!rubricCriteria.length"
              class="text-xs text-muted"
            >
              Добавьте хотя бы один критерий рубрики.
            </p>
          </div>

          <UAlert
            v-if="rubricSumMismatch"
            color="warning"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="`Сумма баллов критериев (${rubricTotal}) должна совпадать с максимумом задания (${rubricRequiredTotal}).`"
          />
        </div>

        <UFormField
          v-if="answerType !== 'extended'"
          label="Ключ (правильный ответ)"
          name="key"
          :description="keyTableConfig
            ? 'Заполните таблицу ответа — значения разложатся по ячейкам.'
            : 'Для автоматической проверки; для развёрнутого ответа не нужен.'"
        >
          <AnswerTable
            v-if="keyTableConfig"
            v-model="key"
            :rows="keyTableConfig.rows"
            :cols="keyTableConfig.cols"
          />
          <UInput
            v-else
            v-model="key"
            class="w-full"
          />
        </UFormField>

        <!-- Правила проверки: для задания без шаблона — настраиваемые -->
        <div
          v-if="freeResponse"
          class="space-y-3 rounded-lg border border-default p-4"
        >
          <div>
            <p class="text-sm font-medium text-highlighted">
              Правила проверки
            </p>
            <p class="mt-1 text-xs text-muted">
              Задание не привязано к шаблону предмета, поэтому стратегию и частичные баллы можно настроить вручную.
            </p>
          </div>
          <ScoringConfigEditor
            v-model="scoringConfig"
            :answer-type="answerType"
          />
        </div>
        <p
          v-else
          class="text-xs text-muted"
        >
          Стратегия автопроверки выбирается автоматически по типу ответа:
          соответствие/пропуски/последовательность — позиционная проверка,
          множественный выбор — по множеству, короткий текст — точное совпадение.
        </p>

        <!-- Дополнительные каналы сдачи (docs/student-submissions.md) -->
        <div class="space-y-4 rounded-lg border border-default p-4">
          <div>
            <p class="text-sm font-medium text-highlighted">
              Дополнительные поля ответа
            </p>
            <p class="mt-1 text-xs text-muted">
              Ученик сможет приложить фото решения, файл или код, а также оставить комментарий. На первом этапе код проверяется преподавателем вручную. Если оставить переключатель выключенным, задание наследует настройки варианта, а если они не заданы — дополнительные каналы отключены.
            </p>
          </div>

          <UCheckbox
            v-model="submissionEnabled"
            label="Включить дополнительные каналы для этого задания"
          />

          <template v-if="submissionEnabled">
            <div class="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <UCheckbox
                v-model="submissionCommentEnabled"
                label="Комментарий или вопрос ученика"
              />
              <UCheckbox
                v-model="submissionFilesEnabled"
                label="Фото и файлы решения"
              />
            </div>

            <div
              v-if="submissionCommentEnabled"
              class="space-y-2"
            >
              <UFormField label="Подпись поля комментария">
                <UInput
                  v-model="submissionCommentPrompt"
                  class="w-full"
                  maxlength="255"
                  placeholder="Комментарий или вопрос преподавателю"
                />
              </UFormField>
            </div>

            <div
              v-if="submissionFilesEnabled"
              class="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              <UFormField label="Максимум файлов">
                <UInput
                  v-model.number="submissionFilesMaxCount"
                  type="number"
                  min="1"
                  max="20"
                  class="w-full"
                />
              </UFormField>
            </div>

            <UCheckbox
              v-model="submissionCodeEnabled"
              label="Код решения (сохраняется и проверяется преподавателем)"
            />

            <div
              v-if="submissionCodeEnabled"
              class="grid grid-cols-1 gap-3 sm:grid-cols-2"
            >
              <UFormField label="Язык по умолчанию">
                <UInput
                  v-model="submissionCodeLanguage"
                  class="w-full"
                  maxlength="32"
                  placeholder="python"
                />
              </UFormField>
            </div>

            <UFormField
              label="Проверка ответа"
              description="Часть 1 проверяется автоматически, Часть 2 — всегда вручную. Файлы, код и комментарий в Части 1 не влияют на балл."
            >
              <USelect
                v-model="submissionReviewPolicy"
                :items="[
                  { label: 'Автоматически', value: 'auto' },
                  { label: 'Автоматически + посмотреть', value: 'advisory' },
                  { label: 'Только вручную', value: 'manual' }
                ]"
                class="w-full"
              />
            </UFormField>
          </template>
        </div>

        <!-- Группа номеров (общее условие) -->
        <div class="space-y-3 rounded-lg border border-default p-4">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-sm font-medium text-highlighted">Группа номеров</span>
            <UBadge
              v-if="currentSpec?.group"
              :label="`групповой №${currentSpec.group}`"
              color="primary"
              variant="subtle"
              size="sm"
            />
            <UBadge
              v-else-if="currentSpec"
              label="сольное"
              color="neutral"
              variant="subtle"
              size="sm"
            />
          </div>
          <p
            v-if="currentSpec?.group"
            class="text-xs text-muted"
          >
            Номер {{ examNumber }} входит в блок с общим условием (шаблон — №{{ currentSpec.group.split('–')[0] }}).
            Задания блока можно привязать к одной группе — общее условие показывается ученику.
          </p>
          <p
            v-else-if="currentSpec"
            class="text-xs text-muted"
          >
            Сольное задание. При необходимости его всё равно можно привязать к группе номеров.
          </p>
          <UFormField
            label="Группа (общее условие)"
            name="stimulus_id"
          >
            <USelect
              v-model="stimulusSelect"
              :items="stimulusItems"
              class="w-full"
            />
          </UFormField>
          <p class="text-xs text-muted">
            Создание и редактирование группы — на отдельной странице: видно состав
            и предпросмотр того, как условие увидят ученики.
          </p>
          <UButton
            label="Создать группу номеров"
            icon="i-lucide-plus"
            color="neutral"
            variant="subtle"
            size="xs"
            @click="router.push({ path: '/dashboard/knowledge-group', query: { subject: props.subject, numbers: currentSpec?.group ?? '' } })"
          />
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
            <RichTextEditor
              v-model="solveText"
              placeholder="Авторское решение…"
              class="w-full"
            />
          </UFormField>
        </div>
      </div>

      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="emit('cancel')"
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
    </UCard>

    <!-- Предпросмотр «как у ученика» -->
    <UCard class="h-fit xl:sticky xl:top-4">
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-base font-semibold text-highlighted">
            Предпросмотр для ученика
          </h2>
          <UBadge
            v-if="previewGroupLabel"
            :label="`№${previewGroupLabel}`"
            color="primary"
            variant="subtle"
            size="sm"
          />
        </div>
      </template>

      <div class="space-y-4">
        <div class="flex flex-wrap items-center gap-2">
          <UBadge
            :label="freeResponse
              ? (freeTaskNumber ? `№${freeTaskNumber}` : 'Без номера')
              : `№${examNumber}`"
            color="primary"
            variant="solid"
            size="sm"
          />
          <UBadge
            v-if="freeResponse"
            :label="`${freeTaskMaxScore} б.`"
            color="neutral"
            variant="subtle"
            size="sm"
          />
          <UBadge
            v-else-if="currentSpec?.max_score"
            :label="`${currentSpec.max_score} б.`"
            color="neutral"
            variant="subtle"
            size="sm"
          />
          <UBadge
            :label="ANSWER_TYPE_LABELS[answerType] ?? answerType"
            color="neutral"
            variant="subtle"
            size="sm"
          />
        </div>

        <!-- Общая группа: показываем, если условие не дублирует текст задания -->
        <div
          v-if="previewStimulus && shouldShowStimulus({ content: previewStimulus.content }, text)"
          class="space-y-2 rounded-lg bg-elevated/60 px-3 py-2 text-sm text-toned"
        >
          <div class="flex flex-wrap items-center gap-2">
            <UBadge
              v-if="previewStimulus.numbers"
              :label="`№${previewStimulus.numbers}`"
              color="primary"
              variant="subtle"
              size="sm"
            />
            <p
              v-if="previewStimulus.title"
              class="text-sm font-semibold text-highlighted"
            >
              {{ previewStimulus.title }}
            </p>
          </div>
          <div class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg">
            <TaskHtml :html="previewStimulus.content" />
          </div>
        </div>

        <div
          v-if="text.trim()"
          class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
        >
          <TaskHtml :html="text" />
        </div>
        <p
          v-else
          class="text-sm italic text-muted"
        >
          Текст задания пока пуст.
        </p>

        <AnswerWidget
          v-model="previewAnswer"
          :answer-type="answerType"
          :spec="previewAnswerSpec"
        />

        <div
          v-if="attachments.length || pendingAttachments.length"
          class="space-y-1 border-t border-default pt-3"
        >
          <p class="text-xs font-medium text-muted uppercase tracking-wide">
            Файлы задания
          </p>
          <a
            v-for="file in attachments"
            :key="file.id"
            :href="fileDownloadUrl(file.id)"
            target="_blank"
            rel="noopener"
            class="flex items-center gap-2 text-sm text-primary hover:underline"
          >
            <UIcon
              name="i-lucide-paperclip"
              class="size-3.5 shrink-0"
            />
            <span class="truncate">{{ file.name }}</span>
          </a>
          <span
            v-for="(file, index) in pendingAttachments"
            :key="`preview:${file.name}:${index}`"
            class="flex items-center gap-2 text-sm text-muted"
          >
            <UIcon
              name="i-lucide-clock"
              class="size-3.5 shrink-0"
            />
            <span class="truncate">{{ file.name }}</span>
          </span>
        </div>

        <div
          v-if="answerType !== 'extended' && key.trim()"
          class="space-y-1 border-t border-default pt-3"
        >
          <p class="text-xs font-medium text-muted uppercase tracking-wide">
            Ключ (правильный ответ)
          </p>
          <span class="font-mono whitespace-pre-line text-sm text-highlighted">{{ formatAnswerLines(key) }}</span>
        </div>
      </div>
    </UCard>
  </div>
</template>
