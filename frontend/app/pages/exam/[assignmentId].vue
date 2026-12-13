<script setup lang="ts">
import type {
  AnswerAttachment,
  AssignmentResponse,
  AttemptDetail,
  AttemptResult,
  AttemptSubmitItem,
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

/**
 * Полноэкранная станция КЕГЭ для режима `simulation`.
 *
 * Сценарий повторяет бланк экзамена: регистрация → инструкция →
 * подтверждение данных → код активации → рабочее место с палитрой заданий,
 * таймером и итоговой таблицей. Ответы отправляются через обычный API
 * попыток, поэтому дополнительная серверная логика не нужна.
 */
definePageMeta({ layout: false, title: 'Станция КЕГЭ' })

const route = useRoute()
const auth = useAuth()
const assignmentsApi = useAssignmentsApi()
const attemptsApi = useAttemptsApi()
const toast = useToast()

const assignmentId = computed(() => Number(route.params.assignmentId))

const assignment = ref<AssignmentResponse | null>(null)
const loading = ref(true)
const loadError = ref('')

// Регистрация и запуск попытки.
const blankNumber = ref('')
const starting = ref(false)
const startError = ref('')

const attempt = ref<StartedAttempt | null>(null)
const result = ref<AttemptResult | null>(null)
const resultViewed = ref(false)
const detail = ref<AttemptDetail | null>(null)
const detailsLoading = ref(false)

// Ответы на текущую попытку.
const answers = ref<Record<string, string>>({})
const payloads = ref<Record<string, ExtendedAnswer>>({})
const comments = ref<Record<string, string>>({})
const codes = ref<Record<string, string>>({})
const codeLanguages = ref<Record<string, string>>({})
const attachmentsByTask = ref<Record<string, AnswerAttachment[]>>({})
const attachmentBusy = ref<Record<string, boolean>>({})

const activeIndex = ref(0)

// Завершение экзамена: досрочное или по таймеру.
const finishing = ref(false)
const finishOverlay = ref(false)
const finishTimedOut = ref(false)
const finishError = ref('')

// Локальный черновик ответов (переживает обрыв связи и перезагрузку).
const draftSaving = ref(false)
const pendingTaskIds = ref<Set<string>>(new Set())
const draftPending = computed(() => pendingTaskIds.value.size)
let draftPersistTimer: ReturnType<typeof setTimeout> | null = null
let draftRetryTimer: ReturnType<typeof setInterval> | null = null

const now = ref(Date.now())
let clockTimer: ReturnType<typeof setInterval> | null = null
let expiredAttemptId: string | null = null

// Полноэкранный режим браузера.
const stationRoot = ref<HTMLElement | null>(null)
const isFullscreen = ref(false)
const helpOpen = ref(false)
const introOpen = ref(false)
const instructionOpen = ref(false)
const helpSlide = ref(0)
const paletteRef = ref<HTMLElement | null>(null)
const taskPaletteRef = ref<HTMLElement | null>(null)

const canUseStation = computed(() => !auth.isTeacher.value)

const tasks = computed<AttemptTask[]>(() => attempt.value?.tasks ?? [])
const activeTask = computed<AttemptTask | null>(() => tasks.value[activeIndex.value] ?? null)

const kimDigits = computed(() => {
  const source = assignment.value?.external_kim ?? assignment.value?.test_template_id ?? 0
  return String(source).replace(/\D/g, '').padStart(10, '0').slice(0, 10)
})
const kimDisplay = computed(() => groupDigits(kimDigits.value, [4, 3, 3]))
const blankDisplay = computed(() => groupDigits(blankNumber.value, [1, 6, 6]))

const subjectTitle = computed(() => {
  switch (assignment.value?.subject) {
    case 'informatics':
      return 'Единый государственный экзамен по информатике'
    case 'history':
      return 'Единый государственный экзамен по истории'
    case 'social_studies':
      return 'Единый государственный экзамен по обществознанию'
    default:
      return 'Единый государственный экзамен'
  }
})

const examEndsAtMs = computed(() => examEndsAt({
  deadline: assignment.value?.deadline,
  startedAt: attempt.value?.started_at,
  durationMinutes: assignment.value?.duration_minutes,
  subject: assignment.value?.subject
}))
const remainingMs = computed(() => {
  if (examEndsAtMs.value == null) {
    return null
  }
  return Math.max(0, examEndsAtMs.value - now.value)
})
const timerLabel = computed(() => {
  if (remainingMs.value == null) {
    return '—:—:—'
  }
  return formatTimer(remainingMs.value)
})
const timerTone = computed<'normal' | 'warning' | 'danger'>(() => {
  const remaining = remainingMs.value
  if (remaining == null) {
    return 'normal'
  }
  if (remaining <= 5 * 60_000) {
    return 'danger'
  }
  if (remaining <= 15 * 60_000) {
    return 'warning'
  }
  return 'normal'
})

const WIDGET_TYPES = new Set(['matching', 'gap_table', 'sequence_order', 'multi_select', 'short_text'])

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
const activeWidgetType = computed(() => {
  const type = activeTask.value?.answer_type
  return type && WIDGET_TYPES.has(type) ? type : null
})
const activeIsExtended = computed(() => activeTask.value?.answer_type === 'extended')
const activeSubmissionConfig = computed(() => activeTask.value?.submission_config ?? null)

const answeredCount = computed(
  () => tasks.value.filter(task => hasAnswer(task.task_id)).length
)

function groupDigits(value: string, groups: number[]): string {
  let offset = 0
  const parts: string[] = []
  for (const size of groups) {
    parts.push(value.slice(offset, offset + size))
    offset += size
  }
  return parts.filter(Boolean).join(' ') || '—'
}

function formatTimer(ms: number): string {
  const total = Math.max(0, Math.ceil(ms / 1000))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = total % 60
  return [hours, minutes, seconds]
    .map(item => String(item).padStart(2, '0'))
    .join(':')
}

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

function setAnswer(taskId: string, value: string | number): void {
  answers.value[taskId] = String(value ?? '')
  markDraftPending(taskId)
}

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

function onAnswerInput(event: Event): void {
  const task = activeTask.value
  if (!task) {
    return
  }
  setAnswer(task.task_id, (event.target as HTMLInputElement).value)
}

function onCommentInput(event: Event): void {
  const task = activeTask.value
  if (!task) {
    return
  }
  setComment(task.task_id, (event.target as HTMLTextAreaElement).value)
}

function onCodeInput(event: Event): void {
  const task = activeTask.value
  if (!task) {
    return
  }
  setCode(task.task_id, (event.target as HTMLTextAreaElement).value)
}

function onCodeLanguageInput(event: Event): void {
  const task = activeTask.value
  if (!task) {
    return
  }
  setCodeLanguage(task.task_id, (event.target as HTMLInputElement).value)
}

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
    const created = await attemptsApi.uploadAttachment(current.attempt_id, task.task_id, file)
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

function selectTask(index: number): void {
  if (index >= 0 && index < tasks.value.length) {
    activeIndex.value = index
  }
}

function step(delta: number): void {
  selectTask(activeIndex.value + delta)
}

/** Все поля варианта для завершения попытки. */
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

function draftSignature(taskId: string): string {
  return JSON.stringify([
    answerOf(taskId),
    payloads.value[taskId] ?? null,
    commentOf(taskId),
    codeOf(taskId),
    codeLanguageOf(taskId)
  ])
}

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

/** Синхронно фиксирует черновик (вызывается и из pagehide). */
function persistDraftNow(): void {
  if (draftPersistTimer) {
    clearTimeout(draftPersistTimer)
    draftPersistTimer = null
  }
  const current = attempt.value
  if (!current) {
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
 * Отправляет ожидающие ответы на сервер. Сетевой обрыв не удаляет
 * локальный черновик — ответы уйдут при следующей попытке.
 */
async function syncDraft(showToast = false): Promise<void> {
  const current = attempt.value
  if (!current || draftSaving.value || !pendingTaskIds.value.size) {
    return
  }
  const taskIds = [...pendingTaskIds.value]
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
      clearDraftPending(taskIds)
      toast.add({
        title: 'Не удалось сохранить ответ на сервере',
        description: apiErrorMessage(err),
        color: 'error'
      })
      return
    }
    if (showToast) {
      toast.add({
        title: 'Ответ сохранён на этом устройстве',
        description: 'Отправим его на сервер, когда связь восстановится.',
        color: 'warning'
      })
    }
    if (!isRetryableError(err)) {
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

function retryPendingDraftWhenVisible(): void {
  if (document.visibilityState === 'visible') {
    retryPendingDraft()
  }
}

async function saveActiveAnswer(): Promise<void> {
  const current = attempt.value
  const task = activeTask.value
  if (!current || !task) {
    return
  }
  markDraftPending(task.task_id)
  persistDraftNow()
  await syncDraft(true)
}

/** Есть ли что очищать в текущем ответе. */
const canClearAnswer = computed(() => {
  const task = activeTask.value
  if (!task) {
    return false
  }
  return answerOf(task.task_id).trim() !== ''
    || !isExtendedAnswerEmpty(payloads.value[task.task_id])
})

/** Очищает поле ответа (включая таблицу) и сохраняет пустое значение. */
function clearActiveAnswer(): void {
  const task = activeTask.value
  if (!task || !canClearAnswer.value) {
    return
  }
  answers.value[task.task_id] = ''
  Reflect.deleteProperty(payloads.value, task.task_id)
  void saveActiveAnswer()
}

function syncFullscreenState(): void {
  isFullscreen.value = Boolean(document.fullscreenElement)
}

async function toggleFullscreen(): Promise<void> {
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen()
      return
    }
    const target = stationRoot.value ?? document.documentElement
    await target.requestFullscreen()
  } catch {
    toast.add({
      title: 'Не удалось переключить полноэкранный режим',
      description: 'Разрешите полноэкранный режим в настройках браузера.',
      color: 'error'
    })
  }
}

function scrollPalette(delta: number): void {
  taskPaletteRef.value?.scrollBy({ top: delta, behavior: 'smooth' })
}

const helpSlides = [
  {
    title: 'Инструкция к заданиям КИМ',
    body: 'В экзаменационных заданиях используются следующие соглашения: логические связки «и», «или», «если…, то…», «тогда и только тогда»; приоритеты арифметических операций; единицы измерения и обозначения. Перед началом работы ознакомьтесь с регламентом и справочными материалами.'
  },
  {
    title: 'Интерфейс станции КЕГЭ',
    body: 'В шапке отображается таймер, номер КИМ и номер бланка. Слева — список заданий и счётчик «Дано ответов». В центре — условие задания и файлы. Справа внизу — поле ввода ответа и кнопки «Очистить» и «Сохранить ответ».'
  },
  {
    title: 'Ввод ответов',
    body: 'Краткий ответ вводится в однострочное поле. Табличный ответ (задания 25–27) вводится в сетку; поддерживается вставка из буфера обмена. Недопустимые символы не сохраняются.'
  }
]

function applyStarted(started: StartedAttempt): void {
  introOpen.value = true

  attempt.value = started
  activeIndex.value = 0
  const localDraft = readAttemptDraft(started.attempt_id)
  const taskIds = new Set(started.tasks.map(task => task.task_id))
  const nextAnswers: Record<string, string> = {}
  const nextPayloads: Record<string, ExtendedAnswer> = {}
  const nextComments: Record<string, string> = {}
  const nextCodes: Record<string, string> = {}
  const nextCodeLanguages: Record<string, string> = {}
  const nextAttachments: Record<string, AnswerAttachment[]> = {}
  for (const task of started.tasks) {
    nextAnswers[task.task_id] = task.user_answer ?? ''
    if (task.payload && typeof task.payload === 'object') {
      nextPayloads[task.task_id] = task.payload as ExtendedAnswer
    }
    if (task.comment) {
      nextComments[task.task_id] = task.comment
    }
    if (task.code) {
      nextCodes[task.task_id] = task.code
    }
    if (task.code_language) {
      nextCodeLanguages[task.task_id] = task.code_language
    } else if (task.submission_config?.code?.language) {
      nextCodeLanguages[task.task_id] = task.submission_config.code.language
    }
    nextAttachments[task.task_id] = task.attachments ?? []
  }
  const restoredPending = (localDraft?.pending ?? []).filter(taskId => taskIds.has(taskId))
  for (const taskId of restoredPending) {
    const saved = localDraft?.answers[taskId]
    if (!saved) {
      continue
    }
    nextAnswers[taskId] = saved.user_answer ?? ''
    if (saved.payload && typeof saved.payload === 'object') {
      nextPayloads[taskId] = saved.payload as ExtendedAnswer
    } else {
      Reflect.deleteProperty(nextPayloads, taskId)
    }
    nextComments[taskId] = saved.comment ?? ''
    nextCodes[taskId] = saved.code ?? ''
    nextCodeLanguages[taskId] = saved.code_language ?? nextCodeLanguages[taskId] ?? ''
  }
  answers.value = nextAnswers
  payloads.value = nextPayloads
  comments.value = nextComments
  codes.value = nextCodes
  codeLanguages.value = nextCodeLanguages
  attachmentsByTask.value = nextAttachments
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
      title: 'Экзамен продолжен',
      description: 'Ранее сохранённые ответы восстановлены.',
      color: 'info'
    })
  }
}

async function beginExam(payload: { blankNumber: string }): Promise<void> {
  if (!assignment.value || starting.value) {
    return
  }
  blankNumber.value = payload.blankNumber
  starting.value = true
  startError.value = ''
  try {
    const started = await attemptsApi.start(assignment.value.id)
    applyStarted(started)
  } catch (err) {
    startError.value = apiErrorMessage(err, 'Не удалось начать экзамен')
  } finally {
    starting.value = false
  }
}

function requestFinish(): void {
  if (!attempt.value || finishing.value) {
    return
  }
  finishTimedOut.value = false
  finishError.value = ''
  finishOverlay.value = true
}

function cancelFinish(): void {
  if (finishing.value || finishTimedOut.value) {
    return
  }
  finishOverlay.value = false
  finishError.value = ''
}

async function submitAttempt(): Promise<void> {
  const current = attempt.value
  if (!current || finishing.value) {
    return
  }
  // Перед отправкой фиксируем ответы локально: при обрыве запроса их можно
  // восстановить и отправить повторно.
  persistDraftNow()
  finishing.value = true
  finishError.value = ''
  try {
    const res = await attemptsApi.submit(current.attempt_id, attemptAnswerItems())
    result.value = res
    attempt.value = null
    pendingTaskIds.value = new Set()
    removeAttemptDraft(current.attempt_id)
    finishOverlay.value = false
    detailsLoading.value = true
    void attemptsApi.detail(res.attempt_id)
      .then((loaded) => {
        detail.value = loaded
      })
      .catch(() => {
        detail.value = null
      })
      .finally(() => {
        detailsLoading.value = false
      })
    toast.add({ title: res.message, color: 'success' })
  } catch (err) {
    finishError.value = apiErrorMessage(err, 'Не удалось отправить ответы')
  } finally {
    finishing.value = false
  }
}

async function load(): Promise<void> {
  if (!Number.isFinite(assignmentId.value)) {
    loadError.value = 'Некорректный идентификатор назначения'
    loading.value = false
    return
  }
  loading.value = true
  loadError.value = ''
  try {
    assignment.value = await assignmentsApi.get(assignmentId.value)
  } catch (err) {
    loadError.value = apiErrorMessage(err, 'Не удалось загрузить экзамен')
  } finally {
    loading.value = false
  }
}

async function exit(): Promise<void> {
  await navigateTo('/dashboard/assignments')
}

// Время на экзамен истекло: показываем окно и сразу отправляем ответы.
watch([attempt, remainingMs], () => {
  const current = attempt.value
  if (!current || result.value) {
    return
  }
  if (remainingMs.value == null || remainingMs.value > 0) {
    return
  }
  if (expiredAttemptId === current.attempt_id) {
    return
  }
  expiredAttemptId = current.attempt_id
  finishTimedOut.value = true
  finishError.value = ''
  finishOverlay.value = true
  void submitAttempt()
})

onMounted(() => {
  clockTimer = setInterval(() => {
    now.value = Date.now()
  }, 1000)
  window.addEventListener('online', retryPendingDraft)
  window.addEventListener('pagehide', persistDraftNow)
  document.addEventListener('visibilitychange', retryPendingDraftWhenVisible)
  document.addEventListener('fullscreenchange', syncFullscreenState)
  syncFullscreenState()
  draftRetryTimer = setInterval(retryPendingDraft, 12_000)
  void load()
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
  document.removeEventListener('fullscreenchange', syncFullscreenState)
  persistDraftNow()
})
</script>

<template>
  <div
    ref="stationRoot"
    class="exam-station"
    @copy.prevent
    @cut.prevent
    @contextmenu.prevent
  >
    <div
      v-if="loading"
      class="station-state"
    >
      <span class="station-spinner" />
      <p>Загрузка экзамена…</p>
    </div>

    <div
      v-else-if="loadError"
      class="station-state"
    >
      <p class="state-title">
        Экзамен недоступен
      </p>
      <p class="state-text">
        {{ loadError }}
      </p>
      <div class="state-actions">
        <button
          type="button"
          class="station-btn"
          @click="load"
        >
          Повторить
        </button>
        <NuxtLink
          to="/dashboard/assignments"
          class="station-link"
        >
          Вернуться к заданиям
        </NuxtLink>
      </div>
    </div>

    <div
      v-else-if="assignment && !canUseStation"
      class="station-state"
    >
      <p class="state-title">
        Станция КЕГЭ
      </p>
      <p class="state-text">
        Полноэкранная имитация экзамена доступна ученикам. Преподаватель может
        открыть обычную карточку назначения.
      </p>
      <NuxtLink
        :to="`/dashboard/assignments/${assignment.id}`"
        class="station-link"
      >
        Открыть карточку назначения
      </NuxtLink>
    </div>

    <div
      v-else-if="assignment && assignment.mode !== 'simulation'"
      class="station-state"
    >
      <p class="state-title">
        Это назначение не является станцией КЕГЭ
      </p>
      <p class="state-text">
        Для этого варианта выбран другой режим прохождения.
      </p>
      <NuxtLink
        :to="`/dashboard/assignments/${assignment.id}`"
        class="station-link"
      >
        Перейти к прохождению
      </NuxtLink>
    </div>

    <!-- Регистрация, инструкция, подтверждение и активация -->
    <ExamRegistration
      v-else-if="assignment && !attempt && !result"
      :kim-number="kimDigits"
      :subject-title="subjectTitle"
      :starting="starting"
      :error="startError"
      @started="beginExam"
    />

    <!-- Рабочее место экзамена -->
    <div
      v-else-if="attempt"
      class="station"
    >
      <header class="station-header">
        <div class="station-header__info">
          <span class="header-item">КИМ № {{ kimDisplay }}</span>
          <span class="header-separator" />
          <span class="header-item header-item--muted">БР № {{ blankDisplay }}</span>
        </div>
        <div
          class="station-timer"
          :class="`station-timer--${timerTone}`"
        >
          <span class="station-timer__value">{{ timerLabel }}</span>
        </div>
        <button
          type="button"
          class="help-btn"
          aria-label="Справка по интерфейсу"
          @click="helpSlide = 0; helpOpen = true"
        >
          ?
        </button>
        <button
          type="button"
          class="fullscreen-btn"
          @click="toggleFullscreen"
        >
          {{ isFullscreen ? 'Свернуть экран' : 'Развернуть на весь экран' }}
        </button>
        <button
          type="button"
          class="finish-btn"
          :disabled="finishing"
          @click="requestFinish"
        >
          Завершить экзамен досрочно
        </button>
      </header>

      <div class="station-main">
        <aside
          ref="taskPaletteRef"
          class="task-palette"
          aria-label="Навигация по заданиям"
        >
          <div class="palette-progress">
            Дано ответов: {{ answeredCount }} / {{ tasks.length }}
          </div>
          <div class="palette-controls">
            <button
              type="button"
              class="palette-scroll"
              aria-label="Вверх"
              @click="scrollPalette(-120)"
            >
              ↑
            </button>
            <button
              type="button"
              class="palette-scroll"
              aria-label="Инструкция"
              @click="helpOpen = true"
            >
              i
            </button>
            <button
              type="button"
              class="palette-scroll"
              aria-label="Вниз"
              @click="scrollPalette(120)"
            >
              ↓
            </button>
          </div>
          <p class="palette-title">
            Задания
          </p>
          <div
            ref="paletteRef"
            class="palette-list"
          >
            <button
              v-for="(task, index) in tasks"
              :key="task.task_id"
              type="button"
              class="palette-cell"
              :class="{
                'palette-cell--active': index === activeIndex,
                'palette-cell--answered': hasAnswer(task.task_id)
              }"
              :aria-label="`Задание ${task.order}`"
              :aria-current="index === activeIndex ? 'step' : undefined"
              @click="selectTask(index)"
            >
              {{ task.number }}
            </button>
          </div>

          <div class="palette-legend">
            <span class="legend-item">
              <span class="legend-dot legend-dot--answered" />
              есть ответ
            </span>
            <span class="legend-item">
              <span class="legend-dot legend-dot--active" />
              текущее
            </span>
          </div>

          <p class="palette-progress">
            Отвечено {{ answeredCount }} из {{ tasks.length }}
          </p>
          <p
            v-if="draftPending"
            class="palette-sync"
          >
            Не сохранено: {{ draftPending }}
          </p>
        </aside>

        <section
          v-if="activeTask"
          class="task-panel"
        >
          <div class="task-panel__head">
            <h1>Задание {{ activeTask.order }}</h1>
            <span class="task-panel__hint">
              {{ activeTask.part === 2 ? 'Развёрнутый ответ' : 'Краткий ответ' }}
            </span>
          </div>

          <div class="task-panel__scroll">
            <div
              v-if="activeTask.stimulus && shouldShowStimulus(activeTask.stimulus, activeTask.text)"
              class="task-stimulus"
            >
              <p
                v-if="activeTask.stimulus.numbers"
                class="stimulus-number"
              >
                №{{ activeTask.stimulus.numbers }}
              </p>
              <p
                v-if="activeTask.stimulus.title"
                class="stimulus-title"
              >
                {{ activeTask.stimulus.title }}
              </p>
              <div class="task-content">
                <TaskHtml :html="activeTask.stimulus.content" />
              </div>
            </div>

            <div class="task-content">
              <TaskHtml :html="activeTask.text" />
            </div>

            <div
              v-if="activeTask.files.length"
              class="task-files"
            >
              <a
                v-for="file in activeTask.files"
                :key="file.id"
                :href="fileDownloadUrl(file.id)"
                target="_blank"
                rel="noopener noreferrer"
                class="task-file"
              >
                <span class="task-file__icon">
                  {{ isImageFile(file.name) ? 'IMG' : 'FILE' }}
                </span>
                <span class="task-file__name">{{ file.name }}</span>
              </a>
            </div>

            <div class="answer-block">
              <label class="answer-label">Ответ</label>

              <AnswerExtended
                v-if="activeIsExtended"
                :key="activeTask.task_id"
                :spec="activeTask.answer_spec"
                :model-value="payloads[activeTask.task_id] ?? null"
                class="answer-widget"
                @update:model-value="setExtended(activeTask.task_id, $event)"
              />
              <AnswerTable
                v-else-if="activeAnswerTable"
                :key="activeTask.task_id"
                :model-value="answerOf(activeTask.task_id)"
                :rows="activeAnswerTable.rows"
                :cols="activeAnswerTable.cols"
                class="answer-widget"
                @update:model-value="setAnswer(activeTask.task_id, $event)"
              />
              <AnswerWidget
                v-else-if="activeWidgetType"
                :key="activeTask.task_id"
                :answer-type="activeWidgetType"
                :spec="activeTask.answer_spec"
                :model-value="answerOf(activeTask.task_id)"
                class="answer-widget"
                @update:model-value="setAnswer(activeTask.task_id, $event)"
              />
              <input
                v-else
                type="text"
                class="answer-input"
                :value="answerOf(activeTask.task_id)"
                autocomplete="off"
                placeholder="Введите ответ"
                @input="onAnswerInput"
              >

              <p class="answer-hint">
                Введите ответ и нажмите «Сохранить ответ». Ответ сохранится и
                будет отправлен даже при обрыве связи.
              </p>
            </div>

            <div
              v-if="activeSubmissionConfig && (activeSubmissionConfig.comment.enabled || activeSubmissionConfig.code.enabled || activeSubmissionConfig.files.enabled)"
              class="extras"
            >
              <p class="extras-title">
                Дополнительные материалы
              </p>

              <label
                v-if="activeSubmissionConfig.comment.enabled"
                class="extras-field"
              >
                <span>{{ activeSubmissionConfig.comment.prompt || 'Комментарий к ответу' }}</span>
                <textarea
                  class="extras-textarea"
                  :value="commentOf(activeTask.task_id)"
                  :maxlength="activeSubmissionConfig.comment.max_length || 2000"
                  rows="3"
                  placeholder="Пояснение к решению"
                  @input="onCommentInput"
                />
              </label>

              <div
                v-if="activeSubmissionConfig.code.enabled"
                class="extras-field"
              >
                <div class="extras-row">
                  <span>Код решения</span>
                  <input
                    type="text"
                    class="extras-language"
                    :value="codeLanguageOf(activeTask.task_id)"
                    placeholder="Язык"
                    @input="onCodeLanguageInput"
                  >
                </div>
                <textarea
                  class="extras-textarea extras-textarea--code"
                  :value="codeOf(activeTask.task_id)"
                  rows="8"
                  placeholder="Вставьте код решения"
                  @input="onCodeInput"
                />
              </div>

              <div
                v-if="activeSubmissionConfig.files.enabled"
                class="extras-field"
              >
                <span>Фото или файлы решения</span>
                <input
                  type="file"
                  class="extras-file"
                  :accept="(activeSubmissionConfig.files.allowed_types || []).join(',')"
                  :disabled="attachmentBusy[activeTask.task_id]"
                  @change="uploadActiveAttachment"
                >
                <ul
                  v-if="(attachmentsByTask[activeTask.task_id] ?? []).length"
                  class="extras-attachments"
                >
                  <li
                    v-for="attachment in (attachmentsByTask[activeTask.task_id] ?? [])"
                    :key="attachment.id"
                  >
                    <a
                      :href="attachment.url"
                      target="_blank"
                      rel="noopener noreferrer"
                    >{{ attachment.filename }}</a>
                    <button
                      type="button"
                      class="attachment-remove"
                      :disabled="attachmentBusy[activeTask.task_id]"
                      @click="removeActiveAttachment(attachment.id)"
                    >
                      Удалить
                    </button>
                  </li>
                </ul>
              </div>
            </div>
          </div>

          <footer class="task-panel__footer">
            <button
              type="button"
              class="arrow-btn"
              :disabled="activeIndex === 0"
              aria-label="Предыдущее задание"
              @click="step(-1)"
            >
              ←
            </button>
            <span class="task-counter">{{ activeIndex + 1 }} / {{ tasks.length }}</span>
            <button
              type="button"
              class="clear-btn"
              :disabled="!canClearAnswer || draftSaving"
              @click="clearActiveAnswer"
            >
              Очистить
            </button>
            <button
              type="button"
              class="save-btn"
              :disabled="draftSaving"
              @click="saveActiveAnswer"
            >
              {{ draftSaving ? 'Сохраняем…' : 'Сохранить ответ' }}
            </button>
            <button
              type="button"
              class="arrow-btn"
              :disabled="activeIndex >= tasks.length - 1"
              aria-label="Следующее задание"
              @click="step(1)"
            >
              →
            </button>
          </footer>
        </section>
      </div>
    </div>

    <!-- Итоги экзамена -->
    <div
      v-else-if="result && !resultViewed"
      class="finish-screen"
    >
      <h2>Экзамен закончен</h2>
      <p>КИМ № {{ kimDisplay }}  БР № {{ blankDisplay }}</p>
      <p>Дано ответов: {{ answeredCount }} / {{ tasks.length }}</p>
      <div class="checksum-block">
        <p>Запишите контрольную сумму в соответствующее поле бланка регистрации</p>
        <strong>{{ result.checksum || '—' }}</strong>
      </div>
      <button
        type="button"
        class="finish-screen__btn"
        @click="resultViewed = true"
      >
        Просмотреть результаты
      </button>
    </div>

    <ExamScoreTable
      v-else-if="result && resultViewed"
      :result="result"
      :detail="detail"
      :loading="detailsLoading"
      :kim-number="kimDisplay"
      :blank-number="blankNumber"
      :show-answers="assignment?.show_answers ?? true"
      @exit="exit"
    />

    <!-- Подтверждение досрочного завершения / отправка по таймеру -->
    <div
      v-if="finishOverlay && attempt"
      class="exam-overlay"
      role="dialog"
      aria-modal="true"
    >
      <div class="overlay-card">
        <h2 class="overlay-title">
          {{ finishTimedOut ? 'Время экзамена истекло' : 'Завершить экзамен досрочно?' }}
        </h2>
        <p class="overlay-text">
          <template v-if="finishTimedOut">
            {{ finishing
              ? 'Отправляем сохранённые ответы на проверку…'
              : 'Время на выполнение работы закончилось. Все введённые ответы отправляются на проверку.' }}
          </template>
          <template v-else>
            После завершения изменить ответы нельзя. Будут отправлены ответы на
            {{ answeredCount }} из {{ tasks.length }} заданий.
          </template>
        </p>
        <p
          v-if="!finishTimedOut && answeredCount < tasks.length"
          class="overlay-warning"
        >
          Без ответа: {{ tasks.length - answeredCount }}.
        </p>
        <p
          v-if="finishError"
          class="overlay-error"
        >
          {{ finishError }}
        </p>

        <div class="overlay-actions">
          <button
            v-if="!finishTimedOut"
            type="button"
            class="overlay-cancel"
            :disabled="finishing"
            @click="cancelFinish"
          >
            Вернуться к заданиям
          </button>
          <button
            type="button"
            class="overlay-confirm"
            :disabled="finishing"
            @click="submitAttempt"
          >
            {{ finishing
              ? 'Отправляем…'
              : (finishError ? 'Повторить отправку' : 'Завершить экзамен') }}
          </button>
        </div>
      </div>
    </div>

    <div
      v-if="focusWarning"
      class="focus-warning"
    >
      Вы покинули страницу экзамена. Вернитесь к выполнению заданий.
      <button
        type="button"
        @click="focusWarning = false"
      >
        Закрыть
      </button>
    </div>

    <div
      v-if="instructionOpen"
      class="help-modal"
      @click.self="instructionOpen = false"
    >
      <div class="help-card instruction-card">
        <h3>Инструкция к заданиям КИМ</h3>
        <p>Перед началом работы. В заданиях используются следующие соглашения.</p>
        <ol class="instruction-list">
          <li>
            <strong>Обозначения для логических связок (операций):</strong>
            <ul>
              <li>а) отрицание (инверсия, логическое НЕ) обозначается ¬ (например, ¬А);</li>
              <li>б) конъюнкция (логическое умножение, логическое И) обозначается ∧ (например, А ∧ В) либо & (например, А & В);</li>
              <li>в) дизъюнкция (логическое сложение, логическое ИЛИ) обозначается ∨ (например, А ∨ В) либо | (например, А | В);</li>
              <li>г) следование (импликация) обозначается → (например, А → В);</li>
              <li>д) тождество обозначается ≡ (например, A ≡ B); выражение A ≡ B истинно тогда и только тогда, когда значения A и B совпадают (либо они оба истинны, либо они оба ложны);</li>
              <li>е) символ 1 используется для обозначения истины (истинного высказывания); символ 0 – для обозначения лжи (ложного высказывания).</li>
            </ul>
          </li>
          <li>Два логических выражения, содержащие переменные, называются равносильными (эквивалентными), если значения этих выражений совпадают при любых значениях переменных. Так, выражения А → В и (¬А) ∨ В равносильны, а А ∨ В и А ∧ В неравносильны (значения выражений разные, например, при А = 1, В = 0).</li>
          <li>Приоритеты логических операций: инверсия (отрицание), конъюнкция (логическое умножение), дизъюнкция (логическое сложение), импликация (следование), тождество. Таким образом, ¬А ∧ В ∨ С ∧ D означает то же, что и ((¬А) ∧ В) ∨ (С ∧ D). Возможна запись А ∧ В ∧ С вместо (А ∧ В) ∧ С. То же относится и к дизъюнкции: возможна запись А ∨ В ∨ С вместо (А ∨ В) ∨ С.</li>
          <li>Обозначения Мбайт и Кбайт используются в традиционном для информатики смысле – как обозначения единиц измерения, соотношение которых с единицей «байт» выражается степенью двойки.</li>
        </ol>
        <button
          type="button"
          class="help-close"
          @click="instructionOpen = false"
        >
          Закрыть
        </button>
      </div>
    </div>

    <div
      v-if="introOpen"
      class="intro-overlay"
    >
      <div class="intro-card">
        <h2>Инструкция к заданиям КИМ</h2>
        <p>Перед началом работы. В заданиях используются следующие соглашения.</p>
        <ol class="instruction-list">
          <li>
            <strong>Обозначения для логических связок (операций):</strong>
            <ul>
              <li>а) отрицание (инверсия, логическое НЕ) обозначается ¬ (например, ¬А);</li>
              <li>б) конъюнкция (логическое умножение, логическое И) обозначается ∧ (например, А ∧ В) либо & (например, А & В);</li>
              <li>в) дизъюнкция (логическое сложение, логическое ИЛИ) обозначается ∨ (например, А ∨ В) либо | (например, А | В);</li>
              <li>г) следование (импликация) обозначается → (например, А → В);</li>
              <li>д) тождество обозначается ≡ (например, A ≡ B); выражение A ≡ B истинно тогда и только тогда, когда значения A и B совпадают (либо они оба истинны, либо они оба ложны);</li>
              <li>е) символ 1 используется для обозначения истины (истинного высказывания); символ 0 – для обозначения лжи (ложного высказывания).</li>
            </ul>
          </li>
          <li>Два логических выражения, содержащие переменные, называются равносильными (эквивалентными), если значения этих выражений совпадают при любых значениях переменных. Так, выражения А → В и (¬А) ∨ В равносильны, а А ∨ В и А ∧ В неравносильны (значения выражений разные, например, при А = 1, В = 0).</li>
          <li>Приоритеты логических операций: инверсия (отрицание), конъюнкция (логическое умножение), дизъюнкция (логическое сложение), импликация (следование), тождество. Таким образом, ¬А ∧ В ∨ С ∧ D означает то же, что и ((¬А) ∧ В) ∨ (С ∧ D). Возможна запись А ∧ В ∧ С вместо (А ∧ В) ∧ С. То же относится и к дизъюнкции: возможна запись А ∨ В ∨ С вместо (А ∨ В) ∨ С.</li>
          <li>Обозначения Мбайт и Кбайт используются в традиционном для информатики смысле – как обозначения единиц измерения, соотношение которых с единицей «байт» выражается степенью двойки.</li>
        </ol>
        <button
          type="button"
          class="intro-close"
          @click="introOpen = false"
        >
          Перейти к заданиям
        </button>
      </div>
    </div>

    <div
      v-if="helpOpen"
      class="help-modal help-modal--fullscreen"
      @click.self="helpOpen = false"
    >
      <div class="help-card">
        <h3>{{ helpSlides[helpSlide].title }}</h3>
        <p>{{ helpSlides[helpSlide].body }}</p>
        <div class="help-nav">
          <button
            type="button"
            :disabled="helpSlide === 0"
            @click="helpSlide -= 1"
          >
            ←
          </button>
          <span>{{ helpSlide + 1 }} / {{ helpSlides.length }}</span>
          <button
            type="button"
            :disabled="helpSlide === helpSlides.length - 1"
            @click="helpSlide += 1"
          >
            →
          </button>
        </div>
        <button
          type="button"
          class="help-close"
          @click="helpOpen = false"
        >
          Закрыть
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.exam-station {
  box-sizing: border-box;
  min-height: 100dvh;
  user-select: none;
  -webkit-user-select: none;
  background: #eef3fa;
  color: #1e325a;
  font-family: system-ui, -apple-system, 'Segoe UI', Roboto, Arial, sans-serif;
}

.station-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 100dvh;
  padding: 32px;
  text-align: center;
}

.state-title {
  margin: 0;
  font-size: 26px;
  font-weight: 600;
}

.state-text {
  max-width: 560px;
  margin: 0;
  color: #5b6b85;
  font-size: 15px;
  line-height: 1.6;
}

.state-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: center;
  gap: 14px;
}

.station-spinner {
  width: 34px;
  height: 34px;
  border: 3px solid #c9d8ea;
  border-top-color: #2ca1c0;
  border-radius: 50%;
  animation: station-spin 0.8s linear infinite;
}

@keyframes station-spin {
  to {
    transform: rotate(360deg);
  }
}

.station-btn,
.station-link {
  border: none;
  background: linear-gradient(#2ca1c0, #0c81a0);
  padding: 10px 22px;
  color: #fff;
  cursor: pointer;
  font-size: 15px;
  text-decoration: none;
}

.station-link {
  background: none;
  color: #0c81a0;
  padding: 0;
  text-decoration: underline;
}

/* ---------------------------------------------------------- рабочее место */

.station {
  display: flex;
  flex-direction: column;
  height: 100dvh;
  overflow: hidden;
}

.station-header {
  background: #1e325a;
  color: #fff;
  display: flex;
  flex: 0 0 60px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 60px;
  background: #1e325a;
  padding: 0 20px;
  color: #fff;
}

.station-header__info {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
  font-size: 17px;
  letter-spacing: 0.4px;
}

.header-item {
  white-space: nowrap;
}

.header-item--muted {
  color: #a8c7f6;
}

.header-separator {
  width: 1px;
  height: 24px;
  background: #3c5580;
}

.station-timer {
  display: flex;
  flex-direction: column;
  align-items: center;
  line-height: 1.1;
}

.station-timer__label {
  color: #a8c7f6;
  font-size: 10px;
  letter-spacing: 1.5px;
  text-transform: uppercase;
}

.station-timer__value {
  font-family: 'Consolas', 'Courier New', monospace;
  font-size: 25px;
  font-variant-numeric: tabular-nums;
  letter-spacing: 1px;
}

.station-timer--warning .station-timer__value {
  color: #ffd166;
}

.station-timer--danger .station-timer__value {
  color: #ff8f97;
}

.fullscreen-btn {
  border: 1px solid #3c5580;
  background: transparent;
  padding: 8px 14px;
  color: #a8c7f6;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  transition: border-color 0.12s ease, color 0.12s ease;
}

.fullscreen-btn:hover {
  border-color: #2ca1c0;
  color: #fff;
}

.help-btn {
  width: 34px;
  height: 34px;
  border: 1px solid #3c5580;
  border-radius: 50%;
  background: transparent;
  color: #fff;
  font-size: 18px;
  font-weight: 700;
  cursor: pointer;
}

.help-btn:hover {
  border-color: #2ca1c0;
  color: #2ca1c0;
}

.finish-btn {
  border: 0;
  background: linear-gradient(#f86d74, #e1414a);
  padding: 9px 16px;
  color: #fff;
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
}

.finish-btn:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.station-main {
  display: flex;
  flex: 1 1 auto;
  gap: 18px;
  min-height: 0;
  padding: 18px;
}

/* ---------------------------------------------------------- палитра */

.task-palette {
  flex: 0 0 236px;
  box-sizing: border-box;
  overflow-y: auto;
  border-radius: 6px;
  background: #fff;
  padding: 16px;
  box-shadow: 0 8px 24px rgb(30 50 90 / 7%);
}

.palette-title {
  margin: 0 0 12px;
  color: #5b6b85;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.4px;
  text-transform: uppercase;
}

.palette-progress {
  padding: 8px 10px;
  margin-bottom: 6px;
  border-radius: 6px;
  background: #1e325a;
  color: #fff;
  font-size: 13px;
  font-weight: 600;
  text-align: center;
}

.palette-controls {
  display: flex;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 8px;
}

.palette-scroll {
  flex: 1;
  height: 34px;
  border: 1px solid #c6d3e4;
  border-radius: 6px;
  background: #fff;
  color: #1e325a;
  font-size: 16px;
  font-weight: 700;
  cursor: pointer;
}

.palette-scroll:hover {
  border-color: #2ca1c0;
  color: #2ca1c0;
}

/* Задания идут столбцом, одно под другим: так список читается как
   оглавление и не «прыгает» при разном количестве заданий. */
.palette-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.palette-cell {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  width: 100%;
  height: 38px;
  padding: 0 14px;
  border: 0;
  border-radius: 5px;
  background: #1e325a;
  color: #a8c7f6;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
  transition: background 0.12s ease, color 0.12s ease;
}

.palette-cell:hover {
  background: #2b4575;
}

.palette-cell--answered {
  background: #2ca1c0;
  color: #fff;
}

.palette-cell--active {
  background: #fff;
  color: #1e325a;
  box-shadow: inset 0 0 0 2px #2ca1c0;
}

.palette-legend {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 18px;
  color: #5b6b85;
  font-size: 12px;
}

.legend-item {
  display: flex;
  align-items: center;
  gap: 8px;
}

.legend-dot {
  width: 12px;
  height: 12px;
  border-radius: 3px;
}

.legend-dot--answered {
  background: #2ca1c0;
}

.legend-dot--active {
  border: 2px solid #2ca1c0;
  background: #fff;
}

.palette-progress {
  margin: 18px 0 0;
  padding-top: 14px;
  border-top: 1px solid #e3ebf5;
  color: #1e325a;
  font-size: 13px;
  font-weight: 600;
}

.palette-sync {
  margin: 6px 0 0;
  color: #c47a00;
  font-size: 12px;
}

/* ---------------------------------------------------------- задание */

.task-panel {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  min-width: 0;
  overflow: hidden;
  border-radius: 6px;
  background: #fff;
  box-shadow: 0 8px 24px rgb(30 50 90 / 7%);
}

.task-panel__head {
  display: flex;
  flex: 0 0 auto;
  align-items: baseline;
  gap: 14px;
  border-bottom: 3px solid #2ca1c0;
  padding: 14px 24px;
}

.task-panel__head h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 600;
}

.task-panel__hint {
  color: #7a879b;
  font-size: 12px;
  letter-spacing: 0.4px;
  text-transform: uppercase;
}

.task-panel__scroll {
  flex: 1 1 auto;
  overflow-y: auto;
  padding: 20px 24px;
}

.task-stimulus {
  margin-bottom: 18px;
  border: 1px solid #d5e0ee;
  border-radius: 6px;
  background: #f8fbff;
  padding: 14px 16px;
}

.stimulus-number {
  display: inline-block;
  margin: 0 0 8px;
  border-radius: 4px;
  background: #2ca1c0;
  padding: 2px 8px;
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

.stimulus-title {
  margin: 0 0 8px;
  color: #1e325a;
  font-size: 14px;
  font-weight: 600;
}

.task-content {
  color: #26364f;
  font-size: 16px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.task-content :deep(img) {
  max-width: 100%;
  border-radius: 6px;
}

.task-content :deep(pre) {
  overflow: auto;
  border-radius: 6px;
  background: #f1f5fb;
  padding: 10px;
}

.task-content :deep(table) {
  width: 100%;
  font-size: 14px;
}

.task-content :deep(td),
.task-content :deep(th) {
  border: 1px solid #c9d5e4;
  padding: 4px 6px;
}

.task-files {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 18px;
}

.task-file {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  border: 1px solid #d5e0ee;
  border-radius: 6px;
  padding: 7px 10px;
  color: #1e325a;
  font-size: 13px;
  text-decoration: none;
}

.task-file:hover {
  background: #f3f8ff;
}

.task-file__icon {
  border-radius: 3px;
  background: #1e325a;
  padding: 2px 5px;
  color: #a8c7f6;
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.5px;
}

.task-file__name {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.answer-block {
  margin-top: 24px;
  border-top: 1px solid #e3ebf5;
  padding-top: 20px;
}

.answer-label {
  display: block;
  margin-bottom: 10px;
  color: #5b6b85;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.4px;
  text-transform: uppercase;
}

.answer-widget {
  width: 100%;
}

.answer-input {
  box-sizing: border-box;
  width: 100%;
  max-width: 560px;
  border: 1px solid #9aa9bc;
  border-radius: 4px;
  outline: none;
  padding: 10px 14px;
  color: #1e325a;
  font-family: inherit;
  font-size: 24px;
  letter-spacing: 1px;
}

.answer-input:focus {
  border-color: #2ca1c0;
  box-shadow: 0 0 0 3px rgb(44 161 192 / 16%);
}

.answer-hint {
  margin: 10px 0 0;
  color: #7a879b;
  font-size: 12px;
}

.extras {
  margin-top: 24px;
  border: 1px solid #e3ebf5;
  border-radius: 6px;
  background: #f8fbff;
  padding: 16px;
}

.extras-title {
  margin: 0 0 12px;
  color: #5b6b85;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 1.4px;
  text-transform: uppercase;
}

.extras-field {
  display: block;
  margin-bottom: 14px;
  color: #34455f;
  font-size: 13px;
}

.extras-field:last-child {
  margin-bottom: 0;
}

.extras-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 8px;
}

.extras-textarea,
.extras-language,
.extras-file {
  box-sizing: border-box;
  width: 100%;
  margin-top: 6px;
  border: 1px solid #c9d5e4;
  border-radius: 4px;
  background: #fff;
  padding: 8px 10px;
  color: #1e325a;
  font-family: inherit;
  font-size: 14px;
}

.extras-textarea {
  resize: vertical;
}

.extras-textarea--code {
  font-family: 'Consolas', 'Courier New', monospace;
  font-size: 12px;
}

.extras-language {
  width: 140px;
  margin-top: 0;
}

.extras-file {
  background: none;
  padding: 0;
  border: 0;
}

.extras-attachments {
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
}

.extras-attachments li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 5px 0;
}

.extras-attachments a {
  color: #0c81a0;
  text-decoration: underline;
}

.attachment-remove {
  border: 0;
  background: none;
  color: #d33a44;
  cursor: pointer;
  font-size: 12px;
  text-decoration: underline;
}

.task-panel__footer {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 14px;
  border-top: 1px solid #e3ebf5;
  padding: 12px 24px;
}

.arrow-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border: 0;
  border-radius: 5px;
  background: #1e325a;
  color: #a8c7f6;
  cursor: pointer;
  font-size: 22px;
  line-height: 1;
}

.arrow-btn:hover:not(:disabled) {
  background: #2b4575;
}

.arrow-btn:disabled {
  cursor: not-allowed;
  opacity: 0.35;
}

.task-counter {
  color: #7a879b;
  font-size: 13px;
}

.clear-btn {
  margin-left: auto;
  border: 1px solid #c6d3e4;
  background: #fff;
  padding: 10px 18px;
  color: #40506b;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
}

.clear-btn:hover:not(:disabled) {
  border-color: #1e325a;
  color: #1e325a;
}

.clear-btn:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

.save-btn {
  margin-left: 10px;
  border: 0;
  background: linear-gradient(#2ca1c0, #0c81a0);
  padding: 11px 26px;
  color: #fff;
  cursor: pointer;
  font-size: 15px;
  font-weight: 600;
}

.save-btn:hover:not(:disabled) {
  filter: brightness(1.06);
}

.save-btn:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

/* ---------------------------------------------------------- окно завершения */

.exam-overlay {
  position: fixed;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgb(18 31 56 / 62%);
  padding: 20px;
}

.overlay-card {
  box-sizing: border-box;
  width: min(480px, 100%);
  border-top: 4px solid #2ca1c0;
  border-radius: 6px;
  background: #fff;
  padding: 26px 28px 22px;
  box-shadow: 0 24px 60px rgb(10 20 40 / 35%);
}

.overlay-title {
  margin: 0 0 12px;
  font-size: 22px;
  font-weight: 600;
}

.overlay-text {
  margin: 0;
  color: #34455f;
  font-size: 15px;
  line-height: 1.55;
}

.overlay-warning {
  margin: 10px 0 0;
  color: #b26a00;
  font-size: 13px;
}

.overlay-error {
  margin: 12px 0 0;
  border-radius: 4px;
  background: #fff0f1;
  padding: 9px 12px;
  color: #c22c37;
  font-size: 13px;
}

.overlay-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 22px;
}

.overlay-cancel,
.overlay-confirm {
  border: 0;
  padding: 10px 20px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
}

.overlay-cancel {
  background: #eef3fa;
  color: #1e325a;
}

.overlay-confirm {
  background: linear-gradient(#2ca1c0, #0c81a0);
  color: #fff;
}

.overlay-cancel:disabled,
.overlay-confirm:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

/* ---------------------------------------------------------- адаптивность */

@media (max-width: 900px) {
  .station-header {
    flex-wrap: wrap;
    height: auto;
    padding: 10px 14px;
  }

  .station-header__info {
    width: 100%;
    justify-content: space-between;
    font-size: 14px;
  }

  .station-timer__value {
    font-size: 21px;
  }

  .finish-btn {
    padding: 8px 12px;
    font-size: 12px;
  }

  .fullscreen-btn {
    padding: 7px 10px;
    font-size: 11px;
  }

  .station-main {
    flex-direction: column;
    overflow-y: auto;
    padding: 12px;
  }

  .task-palette {
    flex: 0 0 auto;
    overflow: visible;
    padding: 12px;
  }

  .palette-list {
    flex-flow: row wrap;
  }

  .palette-cell {
    justify-content: center;
    width: 40px;
    height: 40px;
    padding: 0;
  }

  .palette-legend {
    flex-direction: row;
    gap: 18px;
  }

  .palette-progress {
    margin-top: 12px;
    padding-top: 10px;
  }

  .task-panel {
    overflow: visible;
  }

  .task-panel__scroll {
    overflow: visible;
    padding: 16px;
  }

  .task-panel__head,
  .task-panel__footer {
    padding-right: 16px;
    padding-left: 16px;
  }

  .task-panel__head h1 {
    font-size: 19px;
  }

  .save-btn {
    padding: 10px 16px;
    font-size: 14px;
  }

  .clear-btn {
    padding: 9px 12px;
    font-size: 13px;
  }
}
.focus-warning {
  position: fixed;
  top: 12px;
  left: 50%;
  transform: translateX(-50%);
  z-index: 100;
  padding: 10px 16px;
  border-radius: 8px;
  background: #f0a51e;
  color: #1e325a;
  font-size: 14px;
  font-weight: 600;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.2);
}

.focus-warning button {
  margin-left: 12px;
  border: 0;
  background: transparent;
  color: #1e325a;
  font-weight: 700;
  cursor: pointer;
}

.help-modal {
  position: fixed;
  inset: 0;
  z-index: 200;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.55);
}

.help-card {
  width: min(90vw, 480px);
  padding: 20px;
  border-radius: 12px;
  background: #fff;
  color: #1e325a;
}

.help-card h3 {
  margin: 0 0 10px;
  font-size: 18px;
  font-weight: 700;
}

.help-card p {
  margin: 0 0 16px;
  font-size: 14px;
  line-height: 1.5;
}

.help-card button {
  border: 0;
  border-radius: 6px;
  padding: 8px 16px;
  background: #1e325a;
  color: #fff;
  font-weight: 600;
  cursor: pointer;
}

.finish-screen {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 60vh;
  text-align: center;
  color: #1e325a;
}

.finish-screen h2 {
  font-size: 28px;
  font-weight: 700;
}

.finish-screen p {
  font-size: 16px;
}

.checksum-block {
  margin: 16px 0;
  padding: 16px 24px;
  border-radius: 12px;
  background: #1e325a;
  color: #fff;
}

.checksum-block strong {
  display: block;
  margin-top: 8px;
  font-size: 24px;
  letter-spacing: 2px;
}

.finish-screen__btn {
  margin-top: 12px;
  padding: 10px 20px;
  border: 0;
  border-radius: 8px;
  background: #2ca1c0;
  color: #fff;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
}
.intro-overlay {
  position: fixed;
  inset: 0;
  z-index: 300;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: #1e325a;
  color: #fff;
  overflow-y: auto;
}

.intro-card {
  width: min(900px, 95vw);
  max-height: 90vh;
  overflow-y: auto;
  padding: 24px;
  border-radius: 12px;
  background: #fff;
  color: #1e325a;
}

.intro-card h2 {
  margin: 0 0 12px;
  font-size: 22px;
  font-weight: 700;
}

.intro-close {
  margin-top: 12px;
  padding: 10px 20px;
  border: 0;
  border-radius: 8px;
  background: #2ca1c0;
  color: #fff;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
}

.help-modal--fullscreen {
  padding: 24px;
}

.help-modal--fullscreen .help-card {
  width: min(900px, 95vw);
  max-height: 90vh;
  overflow-y: auto;
}
</style>
