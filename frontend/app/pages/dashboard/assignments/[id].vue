<script setup lang="ts">
import type {
  AnswerAttachment,
  AnswerStatus,
  AssignmentResponse,
  AttemptDetail,
  AttemptResult,
  AttemptSubmitItem,
  AttemptSummary,
  AttemptTask,
  StartedAttempt
} from '~/types/api'
import type { ExtendedAnswer } from '~/utils/answerWidgets'
import { examEndsAt } from '~/utils/examTimer'
import { httpStatus, isRetryableError } from '~/utils/httpRetry'
import {
  readAttemptDraft,
  removeAttemptDraft,
  writeAttemptDraft,
  type DraftAnswer
} from '~/utils/attemptDraftStorage'

definePageMeta({ title: 'Прохождение задания' })

const route = useRoute()
const auth = useAuth()
const api = useAssignmentsApi()
const attemptsApi = useAttemptsApi()
const { downloadFile } = useApi()
const toast = useToast()

const assignmentId = computed(() => Number(route.params.id))
const isStudent = computed(() => !auth.isTeacher.value)

const assignment = ref<AssignmentResponse | null>(null)
const myAttempts = ref<AttemptSummary[]>([])
const loading = ref(false)
const errorMessage = ref('')

const attempt = ref<StartedAttempt | null>(null)
const answers = ref<Record<string, string>>({})
// Структурированные ответы Части 2 (подполя, план) — уходят в `payload`.
const payloads = ref<Record<string, ExtendedAnswer>>({})
// Дополнительные каналы сдачи (docs/student-submissions.md).
const comments = ref<Record<string, string>>({})
const codes = ref<Record<string, string>>({})
const codeLanguages = ref<Record<string, string>>({})
const attachmentsByTask = ref<Record<string, import('~/types/api').AnswerAttachment[]>>({})
const attachmentBusy = ref<Record<string, boolean>>({})
const statuses = ref<Record<string, AnswerStatus>>({})
const solutions = ref<Record<string, string>>({})
const openSolutions = ref<Record<string, boolean>>({})
const correctKeys = ref<Record<string, string>>({})
const activeIndex = ref(0)
const attemptScore = ref(0)
const starting = ref(false)
const submitting = ref(false)
const checking = ref(false)
const result = ref<AttemptResult | null>(null)
const review = ref<AttemptDetail | null>(null)
const confirmSubmitOpen = ref(false)
const downloadingFiles = ref(false)

const draftSaving = ref(false)
/** Задания, ответы по которым ещё не подтверждены сервером (локальный черновик). */
const pendingTaskIds = ref<Set<string>>(new Set())
const draftPending = computed(() => pendingTaskIds.value.size)
let draftPersistTimer: ReturnType<typeof setTimeout> | null = null
let draftRetryTimer: ReturnType<typeof setInterval> | null = null

// Принудительное завершение по времени окончания.
const expiredModalOpen = ref(false)
const expiredSubmitted = ref(false)
const expiredError = ref('')
// Для какой попытки уже показали окно: защита от повторной отправки на каждом тике.
let expiredAttemptId: string | null = null

const isTrainer = computed(() => (assignment.value?.mode ?? 'exam') === 'trainer')
const isSimulation = computed(() => assignment.value?.mode === 'simulation')
const modeLabel = computed(() => {
  if (isTrainer.value) {
    return 'Тренажёр'
  }
  if (isSimulation.value) {
    return 'Станция КЕГЭ'
  }
  return 'Проверочная'
})
const modeIcon = computed(() => {
  if (isTrainer.value) {
    return 'i-lucide-dumbbell'
  }
  if (isSimulation.value) {
    return 'i-lucide-monitor-check'
  }
  return 'i-lucide-clipboard-check'
})
const tasks = computed<AttemptTask[]>(() => attempt.value?.tasks ?? [])

// Слайд 0 — информационный (соглашения), далее задания. Палитра и навигация
// работают по общему индексу. Преподаватель может отключить вводный слайд —
// тогда activeIndex === 0 сразу соответствует первому заданию.
const showIntro = computed(() => assignment.value?.show_intro !== false)
const introOffset = computed(() => (showIntro.value ? 1 : 0))
const taskIndex = computed(() => activeIndex.value - introOffset.value)
const onIntro = computed(() => showIntro.value && activeIndex.value === 0)
const activeTask = computed<AttemptTask | null>(
  () => (taskIndex.value >= 0 ? tasks.value[taskIndex.value] ?? null : null)
)
const activeReview = computed(() =>
  taskIndex.value >= 0 ? review.value?.tasks[taskIndex.value] ?? null : null
)

/** Есть ли в варианте вложенные файлы (тогда показываем кнопку архива). */
const hasFiles = computed(() => {
  const list = review.value ? review.value.tasks : tasks.value
  return list.some(task => (task.files?.length ?? 0) > 0)
})

/**
 * Табличное поле ввода ответа для заданий 25, 26 и 27 (легаси-информатика).
 *
 * Только для заданий без структурного типа ответа: у истории/обществознания
 * тоже бывает №25, но там ответ описывается `answer_spec` и виджетом.
 */
const activeAnswerTable = computed(() => {
  const task = activeTask.value
  if (!task) {
    return null
  }
  const type = task.answer_type ?? 'text'
  if (type !== 'text' && type !== 'table') {
    return null
  }
  return answerTableConfig(task.number)
})

/** Тип ответа для виджета Части 1 (соответствие, последовательность и т.п.). */
const WIDGET_TYPES = new Set(['matching', 'gap_table', 'sequence_order', 'multi_select', 'short_text'])
const activeWidgetType = computed(() => {
  const type = activeTask.value?.answer_type
  return type && WIDGET_TYPES.has(type) ? type : null
})
/** Развёрнутый ответ Части 2 (подполя, план) — рисуется отдельным виджетом. */
const activeIsExtended = computed(() => activeTask.value?.answer_type === 'extended')

/** Табличная форма ответа/ключа (информатика 25–27) в режиме просмотра. */
const activeReviewTable = computed(() => {
  const task = activeReview.value
  if (!task) {
    return null
  }
  const type = task.answer_type ?? 'text'
  if (type !== 'text' && type !== 'table') {
    return null
  }
  return answerTableConfig(task.number)
})

/** Есть ли по заданию содержательный ответ (текст, структура, файл, код, вопрос). */
function hasAnswer(taskId: string): boolean {
  if ((answers.value[taskId] ?? '').trim() !== '') {
    return true
  }
  if (!isExtendedAnswerEmpty(payloads.value[taskId])) {
    return true
  }
  if (commentOf(taskId).trim() || codeOf(taskId).trim()) {
    return true
  }
  return (attachmentsByTask.value[taskId]?.length ?? 0) > 0
}

const answeredCount = computed(
  () => tasks.value.filter(task => hasAnswer(task.task_id)).length
)

interface PaletteItem {
  kind: 'intro' | 'task'
  taskId: string | null
  label: number
  status: AnswerStatus | null
  answered: boolean
}

const palette = computed<PaletteItem[]>(() => {
  // Первый элемент — информационный слайд (соглашения + файлы).
  const intro: PaletteItem = {
    kind: 'intro',
    taskId: null,
    label: 0,
    status: null,
    answered: false
  }
  const items: PaletteItem[] = review.value
    ? review.value.tasks.map(task => ({
        kind: 'task' as const,
        taskId: task.task_id,
        label: task.order,
        status: task.status,
        answered: Boolean(task.user_answer && task.user_answer.trim() !== '')
          || !isExtendedAnswerEmpty(task.payload)
          || Boolean(task.comment?.trim())
          || Boolean(task.code?.trim())
          || (task.attachments?.length ?? 0) > 0
      }))
    : tasks.value.map(task => ({
        kind: 'task' as const,
        taskId: task.task_id,
        label: task.order,
        status: statuses.value[task.task_id] ?? null,
        answered: hasAnswer(task.task_id)
      }))
  return showIntro.value ? [intro, ...items] : items
})

interface StatusMeta {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  icon: string
}

function statusMeta(status: AnswerStatus | null | undefined): StatusMeta {
  switch (status) {
    case 'correct':
      return { label: 'Верно', color: 'success', icon: 'i-lucide-check' }
    case 'partial':
      return { label: 'Частично верно', color: 'warning', icon: 'i-lucide-minus' }
    case 'incorrect':
      return { label: 'Неверно', color: 'error', icon: 'i-lucide-x' }
    case 'на_проверке':
      return { label: 'На проверке', color: 'warning', icon: 'i-lucide-clock' }
    default:
      return { label: 'Нет ответа', color: 'neutral', icon: 'i-lucide-circle' }
  }
}

function paletteColor(item: PaletteItem): 'primary' | 'success' | 'warning' | 'error' | 'neutral' {
  if (item.status === 'correct') {
    return 'success'
  }
  if (item.status === 'partial') {
    return 'warning'
  }
  if (item.status === 'incorrect') {
    return 'error'
  }
  if (!isTrainer.value && item.answered) {
    return 'primary'
  }
  return 'neutral'
}

async function load() {
  if (!Number.isFinite(assignmentId.value)) {
    errorMessage.value = 'Некорректный идентификатор задания'
    return
  }
  loading.value = true
  errorMessage.value = ''
  try {
    assignment.value = await api.get(assignmentId.value)
    if (isStudent.value) {
      myAttempts.value = await attemptsApi.list()
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить задание')
  } finally {
    loading.value = false
  }
}

function resetRun() {
  attempt.value = null
  answers.value = {}
  payloads.value = {}
  comments.value = {}
  codes.value = {}
  codeLanguages.value = {}
  attachmentsByTask.value = {}
  attachmentBusy.value = {}
  statuses.value = {}
  solutions.value = {}
  openSolutions.value = {}
  correctKeys.value = {}
  activeIndex.value = 0
  attemptScore.value = 0
  result.value = null
  review.value = null
  expiredModalOpen.value = false
  expiredSubmitted.value = false
  expiredError.value = ''
  expiredAttemptId = null
  pendingTaskIds.value = new Set()
  if (draftPersistTimer) {
    clearTimeout(draftPersistTimer)
    draftPersistTimer = null
  }
}

onMounted(load)

// Тикающие часы: статус назначения (доступен с / время окончания) пересчитывается сам,
// поэтому страница становится доступной без ручного обновления.
const now = ref(Date.now())
let clockTimer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  clockTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
})

function retryPendingDraftWhenVisible(): void {
  if (document.visibilityState === 'visible') {
    retryPendingDraft()
  }
}

onMounted(() => {
  window.addEventListener('online', retryPendingDraft)
  window.addEventListener('pagehide', persistDraftNow)
  document.addEventListener('visibilitychange', retryPendingDraftWhenVisible)
  draftRetryTimer = setInterval(retryPendingDraft, 12_000)
})

onBeforeUnmount(() => {
  if (clockTimer) {
    clearInterval(clockTimer)
    clockTimer = null
  }
  if (draftRetryTimer) {
    clearInterval(draftRetryTimer)
    draftRetryTimer = null
  }
  if (draftPersistTimer) {
    clearTimeout(draftPersistTimer)
    draftPersistTimer = null
  }
  window.removeEventListener('online', retryPendingDraft)
  window.removeEventListener('pagehide', persistDraftNow)
  document.removeEventListener('visibilitychange', retryPendingDraftWhenVisible)
  persistDraftNow()
})

const deadlineMs = computed(() => examEndsAt({
  deadline: assignment.value?.deadline,
  startedAt: attempt.value?.started_at,
  durationMinutes: assignment.value?.duration_minutes,
  subject: assignment.value?.subject
}))
const remainingMs = computed(() =>
  deadlineMs.value == null ? null : deadlineMs.value - now.value
)
// Предупреждение появляется за 15 минут до времени окончания.
const deadlineWarningText = computed(() => {
  if (remainingMs.value == null || remainingMs.value <= 0) {
    return ''
  }
  if (remainingMs.value > 15 * 60 * 1000) {
    return ''
  }
  return `До окончания варианта ${formatRemaining(remainingMs.value)}. Введённые ответы отправятся автоматически.`
})
const timerLabel = computed(() => {
  if (remainingMs.value == null) {
    return ''
  }
  return remainingMs.value <= 0
    ? 'Время истекло'
    : `До окончания: ${formatRemaining(remainingMs.value)}`
})
const timerColor = computed<'error' | 'warning' | 'neutral'>(() => {
  if (remainingMs.value == null || remainingMs.value > 15 * 60 * 1000) {
    return 'neutral'
  }
  return remainingMs.value <= 0 ? 'error' : 'warning'
})

/** Остаток времени в формате «ЧЧ:ММ:СС» (или «Ч ч ММ мин» для больших сроков). */
function formatRemaining(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  if (hours > 0) {
    return `${hours} ч ${String(minutes).padStart(2, '0')} мин`
  }
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

watch(assignmentId, () => {
  resetRun()
  load()
})

const attemptsUsed = computed(
  () => myAttempts.value.filter(item => item.assignment_id === assignmentId.value).length
)

/** Незавершённая попытка по этому назначению (её можно продолжить, не тратя лимит). */
const unfinishedAttempt = computed(
  () => myAttempts.value.find(
    item => item.assignment_id === assignmentId.value && !item.is_finished
  ) ?? null
)

interface RunStatus {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  canStart: boolean
}

const status = computed<RunStatus>(() => {
  const a = assignment.value
  if (!a) {
    return { label: '', color: 'neutral', canStart: false }
  }
  const current = now.value
  const start = parseUtc(a.start_time)?.getTime()
  const deadline = parseUtc(a.deadline)?.getTime()
  if (start && current < start) {
    return { label: 'Ещё не открыто', color: 'warning', canStart: false }
  }
  if (deadline && current > deadline) {
    // Тренажёр: незавершённую попытку можно продолжить после дедлайна,
    // но новую после дедлайна начать нельзя.
    if (isTrainer.value && unfinishedAttempt.value) {
      return { label: 'Доступно', color: 'success', canStart: true }
    }
    return { label: 'Срок истёк, начать нельзя', color: 'error', canStart: false }
  }
  if (a.max_attempts != null && attemptsUsed.value >= a.max_attempts && !unfinishedAttempt.value) {
    return { label: 'Попытки исчерпаны', color: 'neutral', canStart: false }
  }
  return { label: 'Доступно', color: 'success', canStart: true }
})

// В проверочной/станции при истечении заданного времени это окно инициирует авто-сдачу.
watch([attempt, now], () => {
  const current = attempt.value
  if (!current || !isStudent.value || isTrainer.value || deadlineMs.value == null) {
    return
  }
  if (now.value < deadlineMs.value || expiredAttemptId === current.attempt_id) {
    return
  }
  expiredAttemptId = current.attempt_id
  void openExpiredModal()
})

function setAnswer(taskId: string, value: string | number): void {
  answers.value[taskId] = String(value ?? '')
  markDraftPending(taskId)
}

/** Обновляет структурированный ответ Части 2 и его текстовый предпросмотр. */
function setExtended(taskId: string, value: ExtendedAnswer): void {
  payloads.value[taskId] = value
  answers.value[taskId] = extendedAnswerPreview(value)
  markDraftPending(taskId)
}

function answerOf(taskId: string): string {
  return answers.value[taskId] ?? ''
}

function commentOf(taskId: string): string {
  return comments.value[taskId] ?? ''
}

function codeOf(taskId: string): string {
  return codes.value[taskId] ?? ''
}

function codeLanguageOf(taskId: string): string {
  return codeLanguages.value[taskId] ?? 'python'
}

function setComment(taskId: string, value: string): void {
  comments.value[taskId] = value
  markDraftPending(taskId)
}

function setCode(taskId: string, value: string): void {
  codes.value[taskId] = value
  markDraftPending(taskId)
}

function setCodeLanguage(taskId: string, value: string): void {
  codeLanguages.value[taskId] = value
  markDraftPending(taskId)
}

const activeSubmissionConfig = computed(() => activeTask.value?.submission_config ?? null)

/** Загрузить фото/файл решения к текущему заданию. */
async function uploadActiveAttachment(event: Event): Promise<void> {
  const current = attempt.value
  const task = activeTask.value
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!current || !task || !file) {
    return
  }
  attachmentBusy.value[task.task_id] = true
  try {
    const created = await attemptsApi.uploadAttachment(
      current.attempt_id,
      task.task_id,
      file
    )
    attachmentsByTask.value[task.task_id] = [
      ...(attachmentsByTask.value[task.task_id] ?? []),
      created
    ]
    toast.add({ title: 'Файл добавлен к ответу', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить файл',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    input.value = ''
    attachmentBusy.value[task.task_id] = false
  }
}

/** Удалить файл, приложенный к текущему заданию. */
async function removeActiveAttachment(attachmentId: string): Promise<void> {
  const current = attempt.value
  const task = activeTask.value
  if (!current || !task) {
    return
  }
  attachmentBusy.value[task.task_id] = true
  try {
    await attemptsApi.deleteAttachment(current.attempt_id, task.task_id, attachmentId)
    attachmentsByTask.value[task.task_id] = (
      attachmentsByTask.value[task.task_id] ?? []
    ).filter(item => item.id !== attachmentId)
  } catch (err) {
    toast.add({
      title: 'Не удалось удалить файл',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    attachmentBusy.value[task.task_id] = false
  }
}

/** Ответ для таблицы подтверждения: текст или предпросмотр структуры Части 2. */
function answerPreview(taskId: string): string {
  const text = answerOf(taskId).trim()
  if (text) {
    return text
  }
  const payload = payloads.value[taskId]
  return isExtendedAnswerEmpty(payload) ? '' : extendedAnswerPreview(payload)
}

/**
 * Все поля варианта для завершения попытки: текст + структура Части 2 + доп. каналы.
 *
 * Пустые значения тоже отправляются, чтобы backend удалил/очистил ранее
 * сохранённый черновик, если ученик очистил поле.
 */
function attemptAnswerItems(): AttemptSubmitItem[] {
  return tasks.value.map(task => ({
    task_id: task.task_id,
    user_answer: answerOf(task.task_id),
    payload: payloads.value[task.task_id] ?? undefined,
    comment: commentOf(task.task_id),
    code: codeOf(task.task_id),
    code_language: codeLanguageOf(task.task_id)
  }))
}

/** Снимок одного ответа для сравнения: не изменился ли он за время запроса. */
function draftSignature(taskId: string): string {
  return JSON.stringify([
    answerOf(taskId),
    payloads.value[taskId] ?? null,
    commentOf(taskId),
    codeOf(taskId),
    codeLanguageOf(taskId)
  ])
}

/** Снимок всех ответов для localStorage (ключи правильных ответов сюда не попадают). */
function draftAnswers(): Record<string, DraftAnswer> {
  const snapshot: Record<string, DraftAnswer> = {}
  for (const task of tasks.value) {
    snapshot[task.task_id] = {
      user_answer: answerOf(task.task_id),
      payload: payloads.value[task.task_id] ?? null,
      comment: commentOf(task.task_id),
      code: codeOf(task.task_id),
      code_language: codeLanguageOf(task.task_id)
    }
  }
  return snapshot
}

/** Синхронно фиксирует черновик; вызывается и из pagehide, поэтому без await. */
function persistDraftNow(): void {
  if (draftPersistTimer) {
    clearTimeout(draftPersistTimer)
    draftPersistTimer = null
  }
  const current = attempt.value
  if (!current || !isStudent.value) {
    return
  }
  if (!pendingTaskIds.value.size) {
    removeAttemptDraft(current.attempt_id)
    return
  }
  writeAttemptDraft({
    version: 1,
    attemptId: current.attempt_id,
    assignmentId: current.assignment_id ?? null,
    savedAt: Date.now(),
    pending: [...pendingTaskIds.value],
    answers: draftAnswers()
  })
}

function scheduleDraftPersist(): void {
  if (draftPersistTimer) {
    clearTimeout(draftPersistTimer)
  }
  draftPersistTimer = setTimeout(persistDraftNow, 250)
}

/** Помечает ответ как несохранённый на сервере и пишет локальный снимок. */
function markDraftPending(taskId: string): void {
  pendingTaskIds.value = new Set(pendingTaskIds.value).add(taskId)
  scheduleDraftPersist()
}

function clearDraftPending(taskIds: string[]): void {
  if (!taskIds.length) {
    return
  }
  const next = new Set(pendingTaskIds.value)
  for (const taskId of taskIds) {
    next.delete(taskId)
  }
  pendingTaskIds.value = next
  const current = attempt.value
  if (!next.size && current) {
    removeAttemptDraft(current.attempt_id)
  } else {
    persistDraftNow()
  }
}

/**
 * Отправляет ожидающие ответы на сервер.
 *
 * Вызывается по кнопке, по таймеру и при возвращении связи. Ошибка сети не
 * удаляет локальный черновик: ответы отправятся при следующей попытке.
 */
async function syncDraft(showToast = false): Promise<void> {
  const current = attempt.value
  if (!current || !isStudent.value || draftSaving.value || !pendingTaskIds.value.size) {
    return
  }
  const taskIds = [...pendingTaskIds.value]
  // Если ученик продолжит печатать, пока запрос в пути, сервер подтвердит
  // только отправленный снимок. Более свежие правки должны остаться pending,
  // иначе локальный черновик удалится вместе с несохранённым ответом.
  const sentSignatures = new Map(taskIds.map(taskId => [taskId, draftSignature(taskId)]))
  draftSaving.value = true
  try {
    await attemptsApi.saveDraft(
      current.attempt_id,
      taskIds.map(taskId => ({
        task_id: taskId,
        user_answer: answerOf(taskId),
        payload: payloads.value[taskId] ?? undefined,
        comment: commentOf(taskId),
        code: codeOf(taskId),
        code_language: codeLanguageOf(taskId)
      }))
    )
    const confirmed = taskIds.filter(taskId => draftSignature(taskId) === sentSignatures.get(taskId))
    clearDraftPending(confirmed)
    if (showToast) {
      toast.add({ title: 'Ответ сохранён', color: 'success' })
    }
  } catch (err) {
    const status = httpStatus(err)
    const permanent = status != null && [400, 403, 404, 422].includes(status)
    if (permanent) {
      // Сервер уже не примет этот ответ (попытка закрыта/удалена или ответ
      // не относится к варианту). Повторять бессмысленно.
      clearDraftPending(taskIds)
      toast.add({
        title: 'Не удалось сохранить ответ на сервере',
        description: apiErrorMessage(err),
        color: 'error'
      })
      return
    }
    // Сетевой обрыв/временная ошибка: ответ остаётся в localStorage.
    if (showToast) {
      toast.add({
        title: 'Ответ сохранён на этом устройстве',
        description: 'Отправим его на сервер, когда связь восстановится.',
        color: 'warning'
      })
    }
    if (!isRetryableError(err)) {
      // Например, истёк токен: не теряем ответ, но и не долбим сервер.
      return
    }
  } finally {
    draftSaving.value = false
  }
}

function retryPendingDraft(): void {
  if (!pendingTaskIds.value.size || draftSaving.value || !attempt.value) {
    return
  }
  void syncDraft(false)
}

function selectTask(index: number): void {
  activeIndex.value = index
}

function step(delta: number): void {
  const next = activeIndex.value + delta
  if (next >= 0 && next < palette.value.length) {
    activeIndex.value = next
  }
}

/** Имя ZIP-архива по названию варианта (без запрещённых в файловых системах символов). */
function archiveFilename(): string {
  const title = assignment.value?.variant_title
    ?? `variant-${assignment.value?.test_template_id ?? ''}`
  const safe = title.replace(/[\\/:*?"<>|]+/g, '_').trim()
  return `${safe || 'variant-files'}.zip`
}

/** Скачать все файлы варианта одним архивом (backend спросит их с kompege). */
async function downloadAllFiles(): Promise<void> {
  const templateId = assignment.value?.test_template_id
  if (!templateId) {
    return
  }
  downloadingFiles.value = true
  try {
    await downloadFile(`/api/v1/files/variant/${templateId}/archive`, archiveFilename())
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

async function start() {
  if (!assignment.value) {
    return
  }
  // Имитация экзамена проходит на отдельной полноэкранной станции.
  if (isSimulation.value) {
    await navigateTo(`/exam/${assignment.value.id}`)
    return
  }
  starting.value = true
  errorMessage.value = ''
  try {
    const started = await attemptsApi.start(assignment.value.id)
    resetRun()
    attempt.value = started
    const localDraft = readAttemptDraft(started.attempt_id)
    const taskIds = new Set(started.tasks.map(task => task.task_id))
    const initial: Record<string, string> = {}
    const restored: Record<string, AnswerStatus> = {}
    const restoredPayloads: Record<string, ExtendedAnswer> = {}
    const initialComments: Record<string, string> = {}
    const initialCodes: Record<string, string> = {}
    const initialCodeLanguages: Record<string, string> = {}
    const initialAttachments: Record<string, AnswerAttachment[]> = {}
    for (const task of started.tasks) {
      // Возобновление: подставляем ранее сохранённые ответы.
      initial[task.task_id] = task.user_answer ?? ''
      if (task.payload && typeof task.payload === 'object') {
        restoredPayloads[task.task_id] = task.payload as ExtendedAnswer
      }
      if (task.comment) {
        initialComments[task.task_id] = task.comment
      }
      if (task.code) {
        initialCodes[task.task_id] = task.code
      }
      if (task.code_language) {
        initialCodeLanguages[task.task_id] = task.code_language
      } else if (task.submission_config?.code?.language) {
        initialCodeLanguages[task.task_id] = task.submission_config.code.language
      }
      initialAttachments[task.task_id] = task.attachments ?? []
      // Статусы проверки осмысленны только в тренажёре (там проверка по заданиям).
      if (isTrainer.value && task.status) {
        restored[task.task_id] = task.status
      }
    }
    const restoredPending = (localDraft?.pending ?? []).filter(taskId => taskIds.has(taskId))
    for (const taskId of restoredPending) {
      const saved = localDraft?.answers[taskId]
      if (!saved) {
        continue
      }
      // Локальный черновик новее серверного: он появился при обрыве связи.
      initial[taskId] = saved.user_answer ?? ''
      if (saved.payload && typeof saved.payload === 'object') {
        restoredPayloads[taskId] = saved.payload as ExtendedAnswer
      } else {
        Reflect.deleteProperty(restoredPayloads, taskId)
      }
      initialComments[taskId] = saved.comment ?? ''
      initialCodes[taskId] = saved.code ?? ''
      initialCodeLanguages[taskId] = saved.code_language ?? initialCodeLanguages[taskId] ?? ''
    }
    answers.value = initial
    payloads.value = restoredPayloads
    comments.value = initialComments
    codes.value = initialCodes
    codeLanguages.value = initialCodeLanguages
    attachmentsByTask.value = initialAttachments
    statuses.value = restored
    pendingTaskIds.value = new Set(restoredPending)
    if (restoredPending.length) {
      persistDraftNow()
      toast.add({
        title: 'Ответы восстановлены с этого устройства',
        description: 'Отправляем их на сервер…',
        color: 'info'
      })
      void syncDraft(false)
    }
    if (started.resumed) {
      toast.add({
        title: 'Продолжаем попытку',
        description: 'Ранее сохранённые ответы восстановлены.',
        color: 'info'
      })
    }
  } catch (err) {
    toast.add({
      title: 'Не удалось начать прохождение',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    starting.value = false
  }
}

// ---- Черновик ответов (режим «Проверочная») ----
// Ответ текущего задания сохраняется по явному действию ученика. При обрыве
// связи он остаётся в localStorage и отправляется повторно позже.
async function saveActiveAnswer(): Promise<void> {
  const current = attempt.value
  const task = activeTask.value
  if (!current || !task || isTrainer.value || !isStudent.value) {
    return
  }
  markDraftPending(task.task_id)
  persistDraftNow()
  await syncDraft(true)
}

async function clearActiveAnswer(): Promise<void> {
  const task = activeTask.value
  if (!task) {
    return
  }
  answers.value[task.task_id] = ''
  comments.value[task.task_id] = ''
  codes.value[task.task_id] = ''
  payloads.value = Object.fromEntries(
    Object.entries(payloads.value).filter(([taskId]) => taskId !== task.task_id)
  )
  await saveActiveAnswer()
}

// Ответы сохраняются по явному нажатию «Сохранить ответ в поле»;
// очистка вызывает то же сохранение с пустым значением.

async function checkActive() {
  const task = activeTask.value
  if (!attempt.value || !task) {
    return
  }
  markDraftPending(task.task_id)
  persistDraftNow()
  const sentSignature = draftSignature(task.task_id)
  checking.value = true
  try {
    const res = await attemptsApi.check(
      attempt.value.attempt_id,
      task.task_id,
      answerOf(task.task_id),
      {
        comment: commentOf(task.task_id),
        code: codeOf(task.task_id),
        code_language: codeLanguageOf(task.task_id)
      }
    )
    statuses.value[task.task_id] = res.status
    if (res.solve_text) {
      solutions.value[task.task_id] = res.solve_text
    }
    attemptScore.value = res.attempt_score
    // Сохраняем правильный ключ, но не показываем в интерфейсе
    if (res.correct_key != null) {
      correctKeys.value[task.task_id] = res.correct_key
    }
    // Ответ принят и проверен сервером — локальный черновик больше не нужен.
    // Но если за время проверки ответ изменился, сервер видел старый снимок:
    // оставляем новую версию в очереди на отправку.
    if (draftSignature(task.task_id) === sentSignature) {
      clearDraftPending([task.task_id])
    }
  } catch (err) {
    toast.add({
      title: 'Не удалось проверить ответ',
      description: isRetryableError(err)
        ? 'Ответ сохранён на этом устройстве. Проверим и отправим, когда связь восстановится.'
        : apiErrorMessage(err),
      color: isRetryableError(err) ? 'warning' : 'error'
    })
  } finally {
    checking.value = false
  }
}

/**
 * Обновляет историю и разбор после сдачи в фоне.
 *
 * Раньше submit ждал ещё list() и detail(); если на сервере в этот момент
 * закрывались чужие просроченные попытки, кнопка «Завершить» оставалась в
 * загрузке, хотя работа уже была сдана. Теперь результат показывается сразу.
 */
async function refreshAfterSubmit(attemptId: string): Promise<void> {
  const jobs: Promise<void>[] = []
  if (isStudent.value) {
    jobs.push(
      attemptsApi.list()
        .then((items) => {
          myAttempts.value = items
        })
        .catch(() => {})
    )
  }
  jobs.push(
    attemptsApi.detail(attemptId)
      .then((detail) => {
        review.value = detail
        for (const task of detail.tasks) {
          if (task.status) {
            statuses.value[task.task_id] = task.status
          }
          if (task.key != null) {
            correctKeys.value[task.task_id] = task.key
          }
        }
      })
      .catch(() => {
        review.value = null
      })
  )
  await Promise.allSettled(jobs)
}

/**
 * Отправляет все ответы и переводит страницу к итогам.
 * Возвращает текст ошибки или null при успехе.
 */
async function sendAttempt(showErrorToast = true): Promise<string | null> {
  const current = attempt.value
  if (!current) {
    return null
  }
  // Перед отправкой фиксируем ответы локально: если запрос оборвётся, при
  // следующем открытии они восстановятся и отправятся повторно.
  persistDraftNow()
  submitting.value = true
  try {
    const res = await attemptsApi.submit(current.attempt_id, attemptAnswerItems())
    result.value = res
    attempt.value = null
    review.value = null
    pendingTaskIds.value = new Set()
    removeAttemptDraft(current.attempt_id)
    // Не блокируем итоговый экран повторными запросами: они могут ждать
    // фоновое закрытие просроченных попыток на сервере.
    void refreshAfterSubmit(res.attempt_id)
    toast.add({ title: res.message, color: 'success' })
    return null
  } catch (err) {
    const message = apiErrorMessage(err, 'Не удалось сдать работу')
    if (showErrorToast) {
      toast.add({
        title: 'Не удалось сдать работу',
        description: message,
        color: 'error'
      })
    }
    return message
  } finally {
    submitting.value = false
  }
}

async function submit() {
  if (!attempt.value) {
    return
  }
  confirmSubmitOpen.value = false
  await sendAttempt()
}

async function openExpiredModal() {
  if (!attempt.value) {
    return
  }
  expiredModalOpen.value = true
  expiredSubmitted.value = false
  expiredError.value = ''
  const error = await sendAttempt(false)
  if (error) {
    expiredError.value = error
    return
  }
  expiredSubmitted.value = true
}

async function finishExpiredModal() {
  if (submitting.value) {
    return
  }
  if (expiredSubmitted.value) {
    expiredModalOpen.value = false
    return
  }
  expiredError.value = ''
  const error = await sendAttempt(false)
  if (error) {
    expiredError.value = error
    return
  }
  expiredSubmitted.value = true
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex items-center gap-3">
      <UButton
        to="/dashboard/assignments"
        icon="i-lucide-arrow-left"
        color="neutral"
        variant="ghost"
        aria-label="Назад к заданиям"
      />
      <div class="min-w-0 flex-1">
        <h1 class="text-xl font-semibold text-highlighted truncate">
          {{ assignment ? (assignment.variant_title ?? `Вариант #${assignment.test_template_id}`) : 'Задание' }}
        </h1>
        <p class="text-sm text-muted">
          {{ isStudent ? 'Прохождение назначенного варианта.' : 'Карточка назначения.' }}
        </p>
      </div>
      <UBadge
        v-if="assignment"
        :label="modeLabel"
        :icon="modeIcon"
        :color="isTrainer ? 'primary' : (isSimulation ? 'info' : 'neutral')"
        variant="subtle"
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

    <template v-else-if="assignment">
      <!-- Прохождение (тренажёр / проверочная) -->
      <UCard v-if="attempt">
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                :label="modeLabel"
                :icon="modeIcon"
                color="primary"
                variant="subtle"
              />
              <span class="text-sm text-muted">
                Отвечено: {{ answeredCount }} из {{ tasks.length }}
              </span>
              <UBadge
                v-if="draftPending"
                :label="`Не отправлено: ${draftPending}`"
                color="warning"
                icon="i-lucide-cloud-off"
                variant="subtle"
              />
            </div>
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                v-if="!isTrainer && remainingMs != null"
                :label="timerLabel"
                :color="timerColor"
                icon="i-lucide-timer"
                variant="subtle"
              />
              <span
                v-if="isTrainer"
                class="text-sm text-toned"
              >
                Баллов: <span class="font-semibold text-highlighted">{{ attemptScore }}</span>
              </span>
              <UButton
                :label="isTrainer ? 'Завершить тренировку' : 'Завершить попытку'"
                :icon="isTrainer ? 'i-lucide-flag' : 'i-lucide-send'"
                color="primary"
                size="sm"
                :loading="submitting"
                :disabled="submitting"
                @click="confirmSubmitOpen = true"
              />
            </div>
          </div>
        </template>

        <UAlert
          v-if="!isTrainer && deadlineWarningText"
          class="mb-4"
          color="warning"
          variant="subtle"
          icon="i-lucide-timer"
          :description="deadlineWarningText"
        />

        <!-- Палитра: первый элемент — информационный слайд, далее задания -->
        <div class="flex flex-wrap gap-2">
          <UButton
            v-for="(item, index) in palette"
            :key="index"
            :label="item.kind === 'intro' ? undefined : String(item.label)"
            :icon="item.kind === 'intro' ? 'i-lucide-book-open-text' : undefined"
            :color="paletteColor(item)"
            :variant="index === activeIndex ? 'solid' : 'subtle'"
            size="sm"
            :aria-label="item.kind === 'intro' ? 'Соглашения и файлы' : `Задание ${item.label}`"
            @click="selectTask(index)"
          />
        </div>

        <VariantIntro
          v-if="onIntro"
          :has-files="hasFiles"
          :downloading="downloadingFiles"
          class="mt-6 border-t border-default pt-6"
          @download="downloadAllFiles"
        />
        <!-- Текущее задание -->
        <div
          v-else-if="activeTask"
          class="mt-6 space-y-4 border-t border-default pt-6"
        >
          <div class="flex flex-wrap items-center gap-2">
            <UBadge
              :label="`Задание ${activeTask.order}`"
              color="neutral"
              variant="subtle"
            />
            <UBadge
              v-if="isTrainer && statuses[activeTask.task_id]"
              :label="statusMeta(statuses[activeTask.task_id]).label"
              :color="statusMeta(statuses[activeTask.task_id]).color"
              :icon="statusMeta(statuses[activeTask.task_id]).icon"
              variant="subtle"
            />
            <!-- Правильный ответ в тренажёре не показывается сразу - только после завершения тренировки -->
          </div>

          <!-- Группа номеров: общее условие заданий 19–21 (текст источника, схема) -->
          <div
            v-if="activeTask.stimulus && shouldShowStimulus(activeTask.stimulus, activeTask.text)"
            class="space-y-2 rounded-xl border border-default bg-elevated/40 p-4"
          >
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                v-if="activeTask.stimulus.numbers"
                :label="`№${activeTask.stimulus.numbers}`"
                color="primary"
                variant="subtle"
                size="sm"
              />
              <p
                v-if="activeTask.stimulus.title"
                class="text-sm font-semibold text-highlighted"
              >
                {{ activeTask.stimulus.title }}
              </p>
            </div>
            <div
              class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg"
            >
              <TaskHtml :html="activeTask.stimulus.content" />
            </div>
          </div>

          <div
            class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
          >
            <TaskHtml :html="activeTask.text" />
          </div>

          <div
            v-if="activeTask.files.length"
            class="flex flex-wrap gap-2"
          >
            <a
              v-for="file in activeTask.files"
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
            </a>
          </div>

          <div class="flex flex-wrap items-end gap-3">
            <AnswerExtended
              v-if="activeIsExtended"
              :key="activeTask.task_id"
              class="w-full"
              :spec="activeTask.answer_spec"
              :model-value="payloads[activeTask.task_id] ?? null"
              @update:model-value="setExtended(activeTask.task_id, $event)"
            />
            <AnswerTable
              v-else-if="activeAnswerTable"
              :key="activeTask.task_id"
              :model-value="answerOf(activeTask.task_id)"
              :rows="activeAnswerTable.rows"
              :cols="activeAnswerTable.cols"
              @update:model-value="setAnswer(activeTask.task_id, $event)"
            />
            <AnswerWidget
              v-else-if="activeWidgetType"
              :key="activeTask.task_id"
              class="w-full"
              :answer-type="activeWidgetType"
              :spec="activeTask.answer_spec"
              :model-value="answerOf(activeTask.task_id)"
              @update:model-value="setAnswer(activeTask.task_id, $event)"
            />
            <UInput
              v-else
              :model-value="answerOf(activeTask.task_id)"
              placeholder="Введите ответ"
              icon="i-lucide-pencil-line"
              autocomplete="off"
              class="w-full max-w-md"
              @update:model-value="setAnswer(activeTask.task_id, $event)"
            />
            <UButton
              v-if="isTrainer && !activeIsExtended"
              label="Ответить"
              icon="i-lucide-check-check"
              color="primary"
              :loading="checking"
              @click="checkActive"
            />
            <UButton
              v-if="!isTrainer && isStudent"
              label="Сохранить ответ в поле"
              icon="i-lucide-save"
              color="primary"
              variant="soft"
              :loading="draftSaving"
              @click="saveActiveAnswer"
            />
            <UButton
              v-if="isStudent"
              label="Очистить поле ответа"
              icon="i-lucide-eraser"
              color="neutral"
              variant="outline"
              :disabled="draftSaving"
              @click="clearActiveAnswer"
            />
          </div>

          <p
            v-if="isStudent"
            class="text-xs text-muted"
          >
            Если связь оборвётся, ответ сохранится на этом устройстве и отправится на сервер автоматически.
          </p>

          <!-- Дополнительные каналы сдачи (docs/student-submissions.md) -->
          <div
            v-if="isStudent && activeSubmissionConfig && (activeSubmissionConfig.comment.enabled || activeSubmissionConfig.code.enabled || activeSubmissionConfig.files.enabled)"
            class="space-y-4 rounded-xl border border-default bg-elevated/30 p-4"
          >
            <p class="text-sm font-medium text-highlighted">
              Дополнительные материалы
            </p>

            <div
              v-if="activeSubmissionConfig.comment.enabled"
              class="space-y-2"
            >
              <label class="text-sm font-medium text-toned">
                {{ activeSubmissionConfig.comment.prompt || 'Комментарий или вопрос преподавателю' }}
              </label>
              <UTextarea
                :model-value="commentOf(activeTask.task_id)"
                :rows="3"
                autoresize
                :maxlength="activeSubmissionConfig.comment.max_length || 2000"
                placeholder="Напишите комментарий, если нужно пояснить решение"
                class="w-full"
                @update:model-value="setComment(activeTask.task_id, String($event ?? ''))"
              />
              <p class="text-xs text-muted">
                Комментарий виден преподавателю, но сам по себе не влияет на автоматическую проверку.
              </p>
            </div>

            <div
              v-if="activeSubmissionConfig.code.enabled"
              class="space-y-2"
            >
              <div class="flex flex-wrap items-center gap-3">
                <label class="text-sm font-medium text-toned">Код решения</label>
                <UInput
                  :model-value="codeLanguageOf(activeTask.task_id)"
                  placeholder="Язык (python, cpp, ...)"
                  class="w-44"
                  @update:model-value="setCodeLanguage(activeTask.task_id, String($event ?? ''))"
                />
              </div>
              <UTextarea
                :model-value="codeOf(activeTask.task_id)"
                :rows="10"
                autoresize
                placeholder="Вставьте код решения"
                class="w-full font-mono text-xs"
                @update:model-value="setCode(activeTask.task_id, String($event ?? ''))"
              />
              <p class="text-xs text-muted">
                Сейчас код сохраняется и показывается преподавателю для проверки. Автоматический запуск будет добавлен позже.
              </p>
            </div>

            <div
              v-if="activeSubmissionConfig.files.enabled"
              class="space-y-3"
            >
              <div class="flex flex-wrap items-center gap-3">
                <label class="text-sm font-medium text-toned">Фото или файлы решения</label>
                <input
                  :id="`answer-file-${activeTask.task_id}`"
                  type="file"
                  class="block text-sm text-muted file:mr-3 file:rounded-md file:border-0 file:bg-primary/10 file:px-3 file:py-2 file:text-sm file:font-medium file:text-primary hover:file:bg-primary/15"
                  :accept="(activeSubmissionConfig.files.allowed_types || []).join(',')"
                  :disabled="attachmentBusy[activeTask.task_id]"
                  @change="uploadActiveAttachment"
                >
              </div>
              <p class="text-xs text-muted">
                Можно приложить фото тетради, скриншот или PDF. Максимум {{ activeSubmissionConfig.files.max_count }} файлов.
              </p>

              <div
                v-if="(attachmentsByTask[activeTask.task_id] ?? []).length"
                class="space-y-2"
              >
                <div
                  v-for="attachment in (attachmentsByTask[activeTask.task_id] ?? [])"
                  :key="attachment.id"
                  class="flex items-center justify-between gap-3 rounded-lg border border-default bg-default px-3 py-2"
                >
                  <a
                    :href="attachment.url"
                    target="_blank"
                    rel="noopener noreferrer"
                    class="flex min-w-0 items-center gap-2 text-sm text-primary hover:underline"
                  >
                    <UIcon
                      :name="attachment.content_type.startsWith('image/') ? 'i-lucide-image' : 'i-lucide-file'"
                      class="size-4 shrink-0"
                    />
                    <span class="truncate">{{ attachment.filename }}</span>
                    <span class="shrink-0 text-xs text-muted">{{ Math.max(1, Math.round(attachment.size / 1024)) }} КБ</span>
                  </a>
                  <UButton
                    icon="i-lucide-trash-2"
                    color="error"
                    variant="ghost"
                    size="xs"
                    :loading="attachmentBusy[activeTask.task_id]"
                    @click="removeActiveAttachment(attachment.id)"
                  />
                </div>
              </div>
            </div>
          </div>

          <p
            v-if="activeIsExtended"
            class="text-xs text-muted"
          >
            Развёрнутый ответ проверяет преподаватель по критериям. Сохраните ответ кнопкой ниже.
          </p>

          <p
            v-else-if="activeAnswerTable"
            class="text-xs text-muted"
          >
            Заполните таблицу. Ответ можно скопировать и вставить — значения разложатся по ячейкам.
          </p>

          <UAlert
            v-if="isTrainer && !activeIsExtended && statuses[activeTask.task_id]"
            :color="statusMeta(statuses[activeTask.task_id]).color"
            variant="subtle"
            :icon="statusMeta(statuses[activeTask.task_id]).icon"
            :description="statuses[activeTask.task_id] === 'correct'
              ? 'Верно! Можно перейти к следующему заданию.'
              : statuses[activeTask.task_id] === 'partial'
                ? 'Частично верно: зачтена только часть ответа. Можно попробовать ещё раз.'
                : 'Неверно. Можно исправить ответ и ответить снова.'"
          />
          <UButton
            v-if="isTrainer && solutions[activeTask.task_id]"
            :label="openSolutions[activeTask.task_id] ? 'Скрыть решение' : 'Посмотреть решение'"
            :icon="openSolutions[activeTask.task_id] ? 'i-lucide-eye-off' : 'i-lucide-book-open'"
            color="neutral"
            variant="outline"
            @click="openSolutions[activeTask.task_id] = !openSolutions[activeTask.task_id]"
          />
          <div
            v-if="isTrainer && openSolutions[activeTask.task_id] && solutions[activeTask.task_id]"
            class="task-content rounded-xl border border-default p-4 text-sm leading-relaxed [&_img]:max-w-full [&_img]:rounded-lg"
          >
            <TaskHtml :html="solutions[activeTask.task_id]" />
          </div>
        </div>

        <!-- Навигация под ответами, чтобы не путать её с завершением попытки. -->
        <div class="mt-6 flex items-center justify-between gap-3 border-t border-default pt-4">
          <UButton
            label="Назад"
            icon="i-lucide-chevron-left"
            color="neutral"
            variant="ghost"
            :disabled="activeIndex === 0"
            @click="step(-1)"
          />
          <span class="text-xs text-muted">
            {{ activeIndex + 1 }} из {{ palette.length }}
          </span>
          <UButton
            label="Вперёд"
            trailing-icon="i-lucide-chevron-right"
            color="neutral"
            variant="ghost"
            :disabled="activeIndex >= palette.length - 1"
            @click="step(1)"
          />
        </div>
      </UCard>

      <!-- Итоги -->
      <template v-else-if="result">
        <UCard>
          <template #header>
            <div class="flex items-center gap-2">
              <UIcon
                name="i-lucide-circle-check-big"
                class="size-5 text-success"
              />
              <h2 class="font-semibold text-highlighted">
                {{ isTrainer ? 'Тренировка завершена' : 'Работа сдана' }}
              </h2>
            </div>
          </template>

          <div class="flex flex-wrap items-center gap-8">
            <div>
              <p class="text-3xl font-semibold text-highlighted">
                {{ result.score ?? result.correct_answers }}<span class="text-muted text-xl">/{{ result.max_score ?? result.total_tasks }}</span>
              </p>
              <p class="text-sm text-muted">
                баллов
              </p>
            </div>
            <div v-if="result.test_score != null">
              <p class="text-3xl font-semibold text-primary">
                {{ result.test_score }}
              </p>
              <p class="text-sm text-muted">
                тестовый балл
              </p>
            </div>
            <div>
              <p class="text-3xl font-semibold text-success">
                {{ result.correct_answers }}
              </p>
              <p class="text-sm text-muted">
                верно
              </p>
            </div>
            <div>
              <p class="text-3xl font-semibold text-warning">
                {{ result.partial_answers ?? 0 }}
              </p>
              <p class="text-sm text-muted">
                частично
              </p>
            </div>
            <div>
              <p class="text-3xl font-semibold text-muted">
                {{ result.total_tasks - result.correct_answers - (result.partial_answers ?? 0) }}
              </p>
              <p class="text-sm text-muted">
                неверно / без ответа
              </p>
            </div>
          </div>

          <p
            v-if="!assignment.show_answers"
            class="mt-4 text-sm text-muted"
          >
            Правильные ответы скрыл преподаватель. Видно, где задание решено верно, частично или неверно.
          </p>
          <p
            v-if="assignment.show_solution && review?.solutions_revealed === false"
            class="mt-2 text-sm text-muted"
          >
            Авторское решение станет доступно с попытки {{ assignment.solution_from_attempt }}.
          </p>
        </UCard>

        <UCard>
          <template #header>
            <h2 class="font-semibold text-highlighted">
              Разбор заданий
            </h2>
          </template>

          <div class="flex flex-wrap gap-2">
            <UButton
              v-for="(item, index) in palette"
              :key="index"
              :label="item.kind === 'intro' ? undefined : String(item.label)"
              :icon="item.kind === 'intro' ? 'i-lucide-book-open-text' : undefined"
              :color="paletteColor(item)"
              :variant="index === activeIndex ? 'solid' : 'subtle'"
              size="sm"
              :aria-label="item.kind === 'intro' ? 'Соглашения и файлы' : `Задание ${item.label}`"
              @click="selectTask(index)"
            />
          </div>

          <VariantIntro
            v-if="onIntro"
            :has-files="hasFiles"
            :downloading="downloadingFiles"
            class="mt-6"
            @download="downloadAllFiles"
          />
          <div
            v-else-if="activeReview"
            class="mt-6 space-y-4"
          >
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                :label="`Задание ${activeReview.order}`"
                color="primary"
                variant="subtle"
              />
              <UBadge
                :label="statusMeta(activeReview.status).label"
                :color="statusMeta(activeReview.status).color"
                :icon="statusMeta(activeReview.status).icon"
                variant="subtle"
              />
              <UBadge
                v-if="activeReview.max_points > 1"
                :label="`${activeReview.points ?? 0} из ${activeReview.max_points} баллов`"
                color="neutral"
                variant="subtle"
              />
            </div>

            <!-- Содержимое санитайзится внутри TaskHtml -->
            <div
              class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
            >
              <TaskHtml :html="activeReview.text" />
            </div>

            <div
              v-if="activeReview.files.length"
              class="flex flex-wrap gap-2"
            >
              <a
                v-for="file in activeReview.files"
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
              </a>
            </div>

            <div
              v-if="activeReview.answer_type === 'extended'"
              class="rounded-xl border border-default p-3"
            >
              <AnswerExtended
                :spec="activeReview.answer_spec"
                :model-value="activeReview.payload ?? null"
                readonly
              />
            </div>

            <div
              v-if="activeReview.answer_type !== 'extended'"
              class="grid gap-2 text-sm sm:grid-cols-2"
            >
              <div class="text-muted">
                <p>Ваш ответ:</p>
                <AnswerTable
                  v-if="activeReviewTable"
                  :model-value="activeReview.user_answer ?? ''"
                  :rows="activeReviewTable.rows"
                  :cols="activeReviewTable.cols"
                  readonly
                  class="mt-1"
                />
                <span
                  v-else
                  class="font-mono whitespace-pre-line text-highlighted"
                >{{ formatAnswerLines(activeReview.user_answer) || '—' }}</span>
              </div>
              <div
                v-if="activeReview.key != null"
                class="text-muted"
              >
                <p>Правильный:</p>
                <AnswerTable
                  v-if="activeReviewTable"
                  :model-value="activeReview.key"
                  :rows="activeReviewTable.rows"
                  :cols="activeReviewTable.cols"
                  readonly
                  class="mt-1"
                />
                <span
                  v-else
                  class="font-mono whitespace-pre-line text-highlighted"
                >{{ formatAnswerLines(activeReview.key) }}</span>
              </div>
            </div>

            <div
              v-if="activeReview.solve_text"
              class="rounded-xl border border-primary/30 bg-primary/5 p-4"
            >
              <p class="mb-2 text-sm font-semibold text-highlighted">
                Авторское решение
              </p>
              <div
                class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
              >
                <TaskHtml :html="activeReview.solve_text" />
              </div>
            </div>
          </div>
        </UCard>

        <div class="flex justify-end">
          <UButton
            label="Вернуться к заданиям"
            icon="i-lucide-arrow-left"
            color="neutral"
            variant="subtle"
            to="/dashboard/assignments"
          />
        </div>
      </template>

      <!-- Сведения о назначении / старт -->
      <template v-else>
        <UCard>
          <div class="flex flex-wrap items-center gap-2 mb-4">
            <UBadge
              :label="status.label"
              :color="status.color"
              variant="subtle"
            />
            <UBadge
              :label="modeLabel"
              :icon="modeIcon"
              color="primary"
              variant="subtle"
            />
            <UBadge
              :label="assignment.group_id != null
                ? `Группа: ${assignment.group_name ?? assignment.group_id}`
                : `Ученик: ${assignment.student_username ?? assignment.student_id}`"
              :icon="assignment.group_id != null ? 'i-lucide-users-round' : 'i-lucide-user'"
              color="neutral"
              variant="subtle"
            />
          </div>

          <div class="grid gap-3 text-sm sm:grid-cols-2">
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-calendar-clock"
                class="size-4 text-muted shrink-0"
              />
              <span>Доступен с: {{ formatDateTime(assignment.start_time) }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-calendar-x"
                class="size-4 text-muted shrink-0"
              />
              <span>Время окончания: {{ formatDateTime(assignment.deadline) }}</span>
            </div>
            <div
              v-if="assignment.duration_minutes != null"
              class="flex items-center gap-2 text-toned"
            >
              <UIcon
                name="i-lucide-timer"
                class="size-4 text-muted shrink-0"
              />
              <span>Длительность: {{ assignment.duration_minutes }} мин</span>
            </div>
            <div
              v-if="isStudent && !isTrainer && remainingMs != null"
              class="flex items-center gap-2"
              :class="timerColor === 'error'
                ? 'text-error'
                : (timerColor === 'warning' ? 'text-warning' : 'text-toned')"
            >
              <UIcon
                name="i-lucide-timer"
                class="size-4 shrink-0"
              />
              <span>{{ timerLabel }}</span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                name="i-lucide-repeat"
                class="size-4 text-muted shrink-0"
              />
              <span>
                Попыток: {{ assignment.max_attempts ?? 'без ограничений' }}{{ isStudent ? '' : ' (выдано)' }}
              </span>
            </div>
            <div class="flex items-center gap-2 text-toned">
              <UIcon
                :name="assignment.show_answers ? 'i-lucide-eye' : 'i-lucide-eye-off'"
                class="size-4 text-muted shrink-0"
              />
              <span>{{ assignment.show_answers ? 'Ответы показываются' : 'Ответы скрыты' }}</span>
            </div>
            <div
              v-if="assignment.show_solution"
              class="flex items-center gap-2 text-toned"
            >
              <UIcon
                name="i-lucide-book-open-text"
                class="size-4 text-muted shrink-0"
              />
              <span>
                Решение — с попытки {{ assignment.solution_from_attempt }}
              </span>
            </div>
          </div>

          <template v-if="isStudent">
            <div class="mt-4 pt-4 border-t border-default text-sm text-toned">
              Использовано попыток: <span class="font-medium text-highlighted">{{ attemptsUsed }}</span>{{ assignment.max_attempts != null ? ` из ${assignment.max_attempts}` : '' }}
            </div>
          </template>

          <template v-else>
            <div class="mt-4 pt-4 border-t border-default">
              <UButton
                :to="`/dashboard/variants/${assignment.test_template_id}`"
                label="Открыть вариант с ответами и решениями"
                icon="i-lucide-file-search"
                color="neutral"
                variant="subtle"
              />
            </div>
          </template>
        </UCard>

        <UCard v-if="isStudent">
          <div class="flex flex-col items-center gap-4 py-6 text-center">
            <UIcon
              :name="isTrainer ? 'i-lucide-dumbbell' : 'i-lucide-play-circle'"
              class="size-12 text-muted"
            />
            <div>
              <p class="font-medium text-highlighted">
                {{ !status.canStart
                  ? 'Прохождение недоступно'
                  : (unfinishedAttempt ? 'Продолжить попытку?' : 'Готовы приступить?') }}
              </p>
              <p class="text-sm text-muted mt-1">
                {{ !status.canStart
                  ? status.label
                  : (unfinishedAttempt
                    ? 'У вас есть незавершённая попытка: сохранённые ответы восстановятся, лимит не потратится.'
                    : (isSimulation
                      ? 'Откроется полноэкранная станция КЕГЭ: регистрация, инструкция, подтверждение данных и код активации.'
                      : (isTrainer
                        ? 'Задания открываются по одному. После кнопки «Ответить» вы сразу увидите результат.'
                        : 'Введите ответы на все задания, а затем нажмите «Отправить ответы».'))) }}
              </p>
            </div>
            <UButton
              :label="isSimulation
                ? (unfinishedAttempt ? 'Продолжить экзамен' : 'Открыть станцию экзамена')
                : (unfinishedAttempt ? 'Продолжить' : 'Начать прохождение')"
              :icon="isSimulation
                ? 'i-lucide-monitor-check'
                : (unfinishedAttempt ? 'i-lucide-rotate-ccw' : 'i-lucide-play')"
              color="primary"
              size="lg"
              :loading="starting"
              :disabled="!status.canStart"
              @click="start"
            />
          </div>
        </UCard>
      </template>
    </template>

    <UModal
      v-model:open="confirmSubmitOpen"
      :title="isTrainer ? 'Завершить тренировку?' : 'Завершить попытку?'"
      :description="isTrainer
        ? 'За тренировку будет выставлен итоговый балл. После завершения изменить ответы нельзя.'
        : 'Проверьте ответы перед отправкой. После завершения изменить их нельзя.'"
      :ui="{ content: isStudent ? 'sm:max-w-2xl' : 'sm:max-w-lg' }"
    >
      <template #body>
        <div
          v-if="isStudent"
          class="space-y-3"
        >
          <p class="text-sm text-toned">
            Отвечено: <span class="font-medium text-highlighted">{{ answeredCount }}</span>
            из {{ tasks.length }}.
            <template v-if="answeredCount < tasks.length">
              Без ответа:
              <span class="font-medium text-warning">{{ tasks.length - answeredCount }}</span>.
            </template>
          </p>
          <div class="max-h-[55vh] overflow-y-auto rounded-lg border border-default">
            <table class="w-full text-sm">
              <thead class="sticky top-0 z-10 bg-default">
                <tr class="border-b border-default text-left text-xs uppercase tracking-wide text-muted">
                  <th class="w-28 px-3 py-2 font-medium">
                    № задания
                  </th>
                  <th class="px-3 py-2 font-medium">
                    Ответ
                  </th>
                </tr>
              </thead>
              <tbody class="divide-y divide-default">
                <tr
                  v-for="task in tasks"
                  :key="task.task_id"
                >
                  <td class="px-3 py-2 align-top font-mono text-toned">
                    {{ task.order }}
                  </td>
                  <td class="px-3 py-2 align-top whitespace-pre-line break-words text-highlighted">
                    {{ formatAnswerLines(answerPreview(task.task_id)) || '—' }}
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <p
          v-else
          class="text-sm text-toned"
        >
          После завершения ответы и итоговый балл сохранятся в истории.
        </p>
      </template>
      <template #footer>
        <div class="flex w-full flex-wrap items-center justify-end gap-2">
          <UButton
            label="Вернуться к ответам"
            color="neutral"
            variant="ghost"
            @click="confirmSubmitOpen = false"
          />
          <UButton
            :label="isTrainer ? 'Завершить' : 'Завершить попытку'"
            color="primary"
            :loading="submitting"
            :disabled="submitting"
            @click="submit"
          />
        </div>
      </template>
    </UModal>

    <!-- Время на вариант истекло: ответы отправляются сразу при открытии окна. -->
    <UModal
      v-model:open="expiredModalOpen"
      title="Время на попытку истекло"
      :close="false"
      :dismissible="false"
      :ui="{ content: 'sm:max-w-md' }"
    >
      <template #body>
        <div class="space-y-3">
          <p class="text-sm text-toned">
            {{ expiredSubmitted
              ? 'Все ответы, что вы ввели, сохранены и отправлены на проверку.'
              : 'Время на выполнение варианта истекло. Сохраняем введённые ответы и отправляем их на проверку.' }}
          </p>
          <div
            v-if="submitting"
            class="flex items-center gap-2 text-sm text-muted"
          >
            <UIcon
              name="i-lucide-loader-circle"
              class="size-4 animate-spin"
            />
            <span>Отправляем ответы…</span>
          </div>
          <UAlert
            v-if="expiredError"
            color="error"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="expiredError"
          />
        </div>
      </template>
      <template #footer>
        <UButton
          label="Завершить попытку"
          color="primary"
          class="w-full justify-center"
          :loading="submitting"
          :disabled="submitting"
          @click="finishExpiredModal"
        />
      </template>
    </UModal>
  </div>
</template>
