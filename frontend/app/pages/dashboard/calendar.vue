<script setup lang="ts">
import type {
  AssignmentResponse,
  CalendarColor,
  CalendarEventCreate,
  CalendarEventScope,
  CalendarHomework,
  CalendarItem,
  CalendarRecurrenceUnit,
  GroupResponse,
  StudentCredentials,
  TutorHomeworkAttachment,
  VariantResponse
} from '~/types/api'
import { formatDateTime, localInputToUtc, parseUtc, utcToLocalInput } from '~/utils/datetime'
import {
  assignmentHomeworkOptionLabel,
  calendarHomeworkHref,
  calendarHomeworkTitle,
  variantHomeworkOptionLabel
} from '~/utils/homework'
import { looksLikeHtml, plainTextToHtml, richTextToText } from '~/utils/richText'

definePageMeta({ title: 'Календарь-планер', layout: 'dashboard' })

const auth = useAuth()
const calendarApi = useCalendarApi()
const groupsApi = useGroupsApi()
const usersApi = useUsersApi()
const assignmentsApi = useAssignmentsApi()
const variantsApi = useVariantsApi()
const toast = useToast()
const isTeacher = computed(() => auth.isTeacher.value)

const month = ref(new Date(new Date().getFullYear(), new Date().getMonth(), 1))
const selectedDay = ref(new Date())
const items = ref<CalendarItem[]>([])
const groups = ref<GroupResponse[]>([])
const students = ref<StudentCredentials[]>([])
const loading = ref(false)
const errorMessage = ref('')
const formOpen = ref(false)
const saving = ref(false)
const deleting = ref(false)
const formError = ref('')
const editing = ref<CalendarItem | null>(null)
const editingScope = ref<CalendarEventScope>('series')
const scopeDialogOpen = ref(false)
const scopeTarget = ref<CalendarItem | null>(null)
const scopeAction = ref<'edit' | 'delete'>('edit')
const targetKind = ref<'group' | 'student'>('group')
const eventTitle = ref('')
const eventStart = ref('')
const eventEnd = ref('')
const groupId = ref<number | undefined>()
const studentId = ref<string | undefined>()
const meetingUrl = ref('')
const comment = ref('')
const eventType = ref('Занятие')
const customEventTypes = ref<string[]>([])
const selectedTypes = ref<string[]>([])
const color = ref<CalendarColor>('blue')
const repeatEnabled = ref(false)
const recurrenceInterval = ref(1)
const recurrenceUnit = ref<CalendarRecurrenceUnit>('week')
const recurrenceEndMode = ref<'until' | 'count'>('until')
const recurrenceUntil = ref('')
const recurrenceCount = ref(10)
const lessonType = ref<'репетиторское' | 'нерепетиторское'>('репетиторское')
const lessonStatus = ref<'запланировано' | 'проведено' | 'отменено' | 'неявка_поздняя_отмена'>('запланировано')
const lessonDurationMinutes = ref<number | null>(60)
const lessonTypeOptions = [
  { label: 'Репетиторское', value: 'репетиторское' },
  { label: 'Нерепетиторское', value: 'нерепетиторское' }
]
const lessonStatusOptions = [
  { label: 'Запланировано', value: 'запланировано' },
  { label: 'Проведено', value: 'проведено' },
  { label: 'Отменено', value: 'отменено' },
  { label: 'Неявка / поздняя отмена', value: 'неявка_поздняя_отмена' }
]
const isLessonEventType = computed(() => eventType.value.trim().toLowerCase() === 'занятие')

const homeworkOpen = ref(false)
const homeworkTarget = ref<CalendarItem | null>(null)
const homeworkEditing = ref<CalendarHomework | null>(null)
const homeworkLoading = ref(false)
const homeworkSaving = ref(false)
const homeworkError = ref('')
const homeworkOptionsLoaded = ref(false)
const homeworkAssignments = ref<AssignmentResponse[]>([])
const homeworkVariants = ref<VariantResponse[]>([])
const homeworkAssignmentId = ref<number | undefined>()
const homeworkVariantId = ref<number | undefined>()
const homeworkTitle = ref('')
const homeworkComment = ref('')
const homeworkText = ref('')
const homeworkDueAt = ref('')
const homeworkStatus = ref<'задано' | 'сдано' | 'проверено'>('задано')
const homeworkAttachments = ref<TutorHomeworkAttachment[]>([])
const homeworkPendingFiles = ref<File[]>([])
const homeworkUploadError = ref('')
const homeworkUploading = ref(false)
const homeworkDeletingAttachmentId = ref<string | null>(null)
const homeworkFileInput = ref<HTMLInputElement | null>(null)
const homeworkStatusOptions = [
  { label: 'Задано', value: 'задано' },
  { label: 'Сдано', value: 'сдано' },
  { label: 'Проверено', value: 'проверено' }
]

const commentModalOpen = ref(false)
const commentModalTitle = ref('')
const commentModalHtml = ref<string | null>(null)
const commentModalText = ref('')

const monthLabel = computed(() => month.value.toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' }))
const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']
const groupOptions = computed(() => groups.value.map(group => ({ label: group.name, value: group.id })))
const studentOptions = computed(() => students.value.map(student => ({ label: student.username, value: student.id })))
const colorOptions: { label: string, value: CalendarColor, swatch: string }[] = [
  { label: 'Синий', value: 'blue', swatch: 'bg-sky-500' },
  { label: 'Фиолетовый', value: 'violet', swatch: 'bg-violet-500' },
  { label: 'Зелёный', value: 'green', swatch: 'bg-emerald-500' },
  { label: 'Оранжевый', value: 'orange', swatch: 'bg-orange-500' },
  { label: 'Розовый', value: 'rose', swatch: 'bg-rose-500' },
  { label: 'Бирюзовый', value: 'teal', swatch: 'bg-teal-500' }
]
const defaultEventTypes: { label: string, value: string, color: CalendarColor }[] = [
  { label: 'Занятие', value: 'Занятие', color: 'blue' },
  { label: 'Проверочная', value: 'Проверочная', color: 'violet' },
  { label: 'Домашнее задание', value: 'Домашнее задание', color: 'orange' },
  { label: 'Тренажёр', value: 'Тренажёр', color: 'teal' },
  { label: 'Станция КЕГЭ', value: 'Станция КЕГЭ', color: 'rose' },
  { label: 'Другое', value: 'Другое', color: 'rose' }
]
const eventTypeOptions = computed(() => {
  const values = new Set([
    ...defaultEventTypes.map(item => item.value),
    ...customEventTypes.value
  ])
  for (const item of items.value) {
    values.add(item.event_type)
  }
  return [...values].map(value => ({ label: value, value }))
})
const filteredItems = computed(() => selectedTypes.value.length
  ? items.value.filter(item => selectedTypes.value.includes(item.event_type))
  : items.value
)
const recurrenceUnitOptions = [
  { label: 'дней', value: 'day' as const },
  { label: 'недель', value: 'week' as const },
  { label: 'месяцев', value: 'month' as const }
]

const homeworkTargetLabel = computed(() => {
  const item = homeworkTarget.value
  if (!item) return ''
  return [
    formatDate(item.start_time),
    item.group_name || item.student_name
  ].filter(Boolean).join(' · ')
})

watch(homeworkAssignmentId, (value) => {
  if (value != null) homeworkVariantId.value = undefined
})
watch(homeworkVariantId, (value) => {
  if (value != null) homeworkAssignmentId.value = undefined
})

function localDateKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function itemMatchesDay(item: CalendarItem, date: Date): boolean {
  const key = localDateKey(date)
  return [item.start_time, item.soft_deadline, item.deadline, item.submitted_at]
    .concat(item.submissions.map(submission => submission.submitted_at))
    .some(value => value && parseUtc(value) && localDateKey(parseUtc(value)!) === key)
}

const calendarDays = computed(() => {
  const first = new Date(month.value.getFullYear(), month.value.getMonth(), 1)
  const mondayOffset = (first.getDay() + 6) % 7
  const gridStart = new Date(first.getFullYear(), first.getMonth(), 1 - mondayOffset)
  return Array.from({ length: 42 }, (_, index) => new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + index))
})

const selectedItems = computed(() => filteredItems.value.filter(item => itemMatchesDay(item, selectedDay.value)))
const selectedLabel = computed(() => selectedDay.value.toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' }))
const todayKey = localDateKey(new Date())

function itemsForDay(day: Date) {
  return filteredItems.value.filter(item => itemMatchesDay(item, day))
}

function dayClass(day: Date): string {
  const selected = localDateKey(day) === localDateKey(selectedDay.value)
  const inMonth = day.getMonth() === month.value.getMonth()
  return [
    'min-h-24 border-b border-r border-default p-1.5 text-left transition-colors sm:min-h-32 sm:p-2',
    selected ? 'bg-primary/5 ring-1 ring-inset ring-primary' : 'hover:bg-elevated/60',
    !inMonth ? 'text-dimmed' : ''
  ].filter(Boolean).join(' ')
}

function colorClass(value: CalendarColor): string {
  return ({
    blue: 'bg-sky-500', violet: 'bg-violet-500', green: 'bg-emerald-500',
    orange: 'bg-orange-500', rose: 'bg-rose-500', teal: 'bg-teal-500'
  })[value]
}

function defaultColorForType(value: string): CalendarColor {
  return defaultEventTypes.find(item => item.value === value)?.color ?? 'rose'
}

function onEventTypeChange(value?: string) {
  if (value) color.value = defaultColorForType(value)
}

function createEventType(value: string | { label?: string, value?: string }) {
  const type = (typeof value === 'string' ? value : value.value ?? value.label ?? '').trim()
  if (!type) return
  if (!customEventTypes.value.includes(type)) {
    customEventTypes.value.push(type)
  }
  eventType.value = type
  color.value = defaultColorForType(type)
}

function eventTypeBadgeColor(value: string): 'primary' | 'warning' | 'success' | 'info' | 'neutral' {
  if (value === 'Занятие') return 'primary'
  if (value === 'Проверочная') return 'warning'
  if (value === 'Тренажёр') return 'success'
  if (value === 'Домашнее задание') return 'info'
  return 'neutral'
}

function lessonStatusLabel(value: string | null | undefined): string | null {
  const labels: Record<string, string> = {
    запланировано: 'Запланировано',
    проведено: 'Проведено',
    отменено: 'Отменено',
    неявка_поздняя_отмена: 'Неявка / поздняя отмена'
  }
  return value ? (labels[value] ?? value) : null
}

function lessonStatusColor(value: string | null | undefined): 'info' | 'success' | 'error' | 'warning' | 'neutral' {
  if (value === 'проведено') return 'success'
  if (value === 'отменено') return 'error'
  if (value === 'неявка_поздняя_отмена') return 'warning'
  if (value === 'запланировано') return 'info'
  return 'neutral'
}

function lessonTypeLabel(value: string | null | undefined): string | null {
  if (value === 'репетиторское') return 'Репетиторское'
  if (value === 'нерепетиторское') return 'Нерепетиторское'
  return value ?? null
}

function formatTime(value?: string | null): string {
  const date = parseUtc(value)
  return date ? date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }) : ''
}

function formatDate(value?: string | null): string {
  const date = parseUtc(value)
  return date ? date.toLocaleString('ru-RU', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''
}

function recurrenceLabel(item: CalendarItem): string | null {
  if (item.recurrence_interval == null || item.recurrence_unit == null) return null
  const unit = { day: 'дн.', week: 'нед.', month: 'мес.' }[item.recurrence_unit]
  const end = item.recurrence_count != null
    ? `всего ${item.recurrence_count} занятий`
    : item.recurrence_until
      ? `до ${new Date(`${item.recurrence_until}T00:00:00`).toLocaleDateString('ru-RU')}`
      : ''
  return `Каждые ${item.recurrence_interval} ${unit}${end ? ` · ${end}` : ''}`
}

function rangeValue(date: Date): string {
  return date.toISOString().slice(0, 19)
}

function openCommentModal(source: 'event' | 'homework', commentValue: string) {
  commentModalTitle.value = source === 'event' ? 'Комментарий к событию' : 'Комментарий к домашнему заданию'
  if (source === 'event' && looksLikeHtml(commentValue)) {
    commentModalHtml.value = commentValue
    commentModalText.value = ''
  } else {
    commentModalHtml.value = null
    commentModalText.value = commentValue
  }
  commentModalOpen.value = true
}

async function loadCalendar() {
  loading.value = true
  errorMessage.value = ''
  const startLocal = new Date(month.value.getFullYear(), month.value.getMonth(), 1 - 7)
  const endLocal = new Date(month.value.getFullYear(), month.value.getMonth() + 1, 8)
  try {
    items.value = await calendarApi.list(rangeValue(startLocal), rangeValue(endLocal))
  } catch (error) {
    errorMessage.value = apiErrorMessage(error, 'Не удалось загрузить календарь')
  } finally {
    loading.value = false
  }
}

function changeMonth(delta: number) {
  month.value = new Date(month.value.getFullYear(), month.value.getMonth() + delta, 1)
  selectedDay.value = new Date(month.value)
  void loadCalendar()
}

function goToday() {
  const today = new Date()
  month.value = new Date(today.getFullYear(), today.getMonth(), 1)
  selectedDay.value = today
  void loadCalendar()
}

function startNewEvent() {
  editing.value = null
  editingScope.value = 'series'
  formError.value = ''
  eventTitle.value = ''
  eventStart.value = `${localDateKey(selectedDay.value)}T11:00`
  eventEnd.value = `${localDateKey(selectedDay.value)}T12:00`
  targetKind.value = 'group'
  groupId.value = groups.value[0]?.id
  studentId.value = undefined
  meetingUrl.value = ''
  comment.value = ''
  eventType.value = 'Занятие'
  color.value = 'blue'
  repeatEnabled.value = false
  recurrenceInterval.value = 1
  recurrenceUnit.value = 'week'
  recurrenceEndMode.value = 'until'
  recurrenceUntil.value = ''
  recurrenceCount.value = 10
  lessonType.value = 'репетиторское'
  lessonStatus.value = 'запланировано'
  lessonDurationMinutes.value = 60
  formOpen.value = true
}

function requestEventAction(item: CalendarItem, action: 'edit' | 'delete') {
  if (item.kind !== 'lesson' || !isTeacher.value) return
  if (item.recurrence_unit) {
    scopeTarget.value = item
    scopeAction.value = action
    scopeDialogOpen.value = true
    return
  }
  if (action === 'edit') openEventForm(item, 'series')
  else void deleteCalendarEvent(item, 'series')
}

function chooseEventScope(scope: CalendarEventScope) {
  const item = scopeTarget.value
  scopeDialogOpen.value = false
  scopeTarget.value = null
  if (!item) return
  if (scopeAction.value === 'edit') openEventForm(item, scope)
  else void deleteCalendarEvent(item, scope)
}

function openEventForm(item: CalendarItem, scope: CalendarEventScope) {
  editing.value = item
  editingScope.value = scope
  formError.value = ''
  const isOccurrence = scope === 'occurrence'
  eventTitle.value = isOccurrence ? item.title : item.series_title ?? item.title
  eventStart.value = utcToLocalInput(isOccurrence ? item.start_time : item.series_start_time ?? item.start_time)
  eventEnd.value = utcToLocalInput(isOccurrence ? item.end_time : item.series_end_time ?? item.end_time)
  targetKind.value = item.group_id != null ? 'group' : 'student'
  groupId.value = item.group_id ?? undefined
  studentId.value = item.student_id ?? undefined
  meetingUrl.value = (isOccurrence ? item.meeting_url : item.series_meeting_url ?? item.meeting_url) ?? ''
  comment.value = plainTextToHtml((isOccurrence ? item.comment : item.series_comment ?? item.comment) ?? '')
  eventType.value = item.event_type
  color.value = isOccurrence ? item.color : item.series_color ?? item.color
  repeatEnabled.value = item.recurrence_interval != null
  recurrenceInterval.value = item.recurrence_interval ?? 1
  recurrenceUnit.value = item.recurrence_unit ?? 'week'
  recurrenceEndMode.value = item.recurrence_count != null ? 'count' : 'until'
  recurrenceUntil.value = item.recurrence_until ?? ''
  recurrenceCount.value = item.recurrence_count ?? 10
  lessonType.value = (item.lesson_type as typeof lessonType.value) ?? 'репетиторское'
  lessonStatus.value = (item.lesson_status as typeof lessonStatus.value) ?? 'запланировано'
  lessonDurationMinutes.value = item.duration_minutes ?? 60
  formOpen.value = true
}

async function saveEvent() {
  formError.value = ''
  if (!eventTitle.value.trim() || !eventStart.value) {
    formError.value = 'Укажите название и время начала'
    return
  }
  if (!eventType.value.trim()) {
    formError.value = 'Укажите тип события'
    return
  }
  if (targetKind.value === 'group' && groupId.value == null) {
    formError.value = 'Выберите группу'
    return
  }
  if (targetKind.value === 'student' && !studentId.value) {
    formError.value = 'Выберите ученика'
    return
  }
  const start = localInputToUtc(eventStart.value)
  const end = localInputToUtc(eventEnd.value)
  if (start && end && start >= end) {
    formError.value = 'Окончание должно быть позже начала'
    return
  }
  const managesSeries = !editing.value || editingScope.value === 'series'
  if (managesSeries && repeatEnabled.value && recurrenceEndMode.value === 'until' && !recurrenceUntil.value) {
    formError.value = 'Укажите дату окончания повторений'
    return
  }
  if (
    managesSeries
    && repeatEnabled.value
    && recurrenceEndMode.value === 'until'
    && recurrenceUntil.value < eventStart.value.slice(0, 10)
  ) {
    formError.value = 'Дата окончания повторений не может быть раньше первого события'
    return
  }
  const commentHtml = comment.value.trim()
  const hasComment = richTextToText(commentHtml).trim().length > 0
  const body: CalendarEventCreate = {
    title: eventTitle.value.trim(),
    event_type: eventType.value.trim(),
    starts_at: start!,
    ends_at: end,
    group_id: targetKind.value === 'group' ? groupId.value : null,
    student_id: targetKind.value === 'student' ? studentId.value : null,
    meeting_url: meetingUrl.value.trim() || null,
    comment: hasComment ? commentHtml : null,
    color: color.value
  }
  if (isLessonEventType.value) {
    body.lesson_type = lessonType.value
    body.lesson_status = lessonStatus.value
    body.duration_minutes = lessonDurationMinutes.value ?? null
  }
  if (!editing.value || editingScope.value === 'series') {
    body.recurrence_interval = repeatEnabled.value ? recurrenceInterval.value : null
    body.recurrence_unit = repeatEnabled.value ? recurrenceUnit.value : null
    body.recurrence_until = repeatEnabled.value && recurrenceEndMode.value === 'until' ? recurrenceUntil.value : null
    body.recurrence_count = repeatEnabled.value && recurrenceEndMode.value === 'count' ? recurrenceCount.value : null
  }
  saving.value = true
  try {
    if (editing.value?.event_id != null) {
      await calendarApi.update(editing.value.event_id, body, editingScope.value, editing.value.occurrence_start)
    } else {
      await calendarApi.create(body)
    }
    formOpen.value = false
    toast.add({ title: editing.value ? 'Событие обновлено' : 'Событие добавлено в календарь', color: 'success' })
    await loadCalendar()
  } catch (error) {
    formError.value = apiErrorMessage(error, 'Не удалось сохранить событие')
  } finally {
    saving.value = false
  }
}

async function deleteCalendarEvent(item: CalendarItem, scope: CalendarEventScope) {
  if (item.event_id == null) return
  deleting.value = true
  try {
    await calendarApi.remove(item.event_id, scope, item.occurrence_start)
    if (editing.value?.event_id === item.event_id) formOpen.value = false
    toast.add({
      title: scope === 'series' && item.recurrence_unit ? 'Последовательность удалена' : 'Событие удалено',
      color: 'success'
    })
    await loadCalendar()
  } catch (error) {
    formError.value = apiErrorMessage(error, 'Не удалось удалить событие')
  } finally {
    deleting.value = false
  }
}

async function deleteEvent() {
  if (editing.value) await deleteCalendarEvent(editing.value, editingScope.value)
}

async function loadHomeworkOptions() {
  if (homeworkOptionsLoaded.value || homeworkLoading.value) return
  homeworkLoading.value = true
  homeworkError.value = ''
  try {
    const [assignmentList, variantList] = await Promise.all([
      assignmentsApi.list(),
      variantsApi.list('personal')
    ])
    homeworkAssignments.value = assignmentList
    homeworkVariants.value = variantList
    homeworkOptionsLoaded.value = true
  } catch (error) {
    homeworkError.value = apiErrorMessage(error, 'Не удалось загрузить назначения и личные варианты')
  } finally {
    homeworkLoading.value = false
  }
}

const homeworkAssignmentOptions = computed(() => {
  const target = homeworkTarget.value
  const filtered = homeworkAssignments.value.filter((item) => {
    if (!target) return true
    if (target.group_id != null) return item.group_id === target.group_id
    if (target.student_id) return item.student_id === target.student_id
    return true
  })
  return filtered.map(item => ({ label: assignmentHomeworkOptionLabel(item), value: item.id }))
})

const homeworkVariantOptions = computed(() =>
  homeworkVariants.value.map(item => ({ label: variantHomeworkOptionLabel(item), value: item.id }))
)

function openHomeworkModal(item: CalendarItem, existing?: CalendarHomework) {
  if (!isTeacher.value || item.kind !== 'lesson' || item.event_id == null || !item.occurrence_start) return
  homeworkTarget.value = item
  homeworkEditing.value = existing ?? null
  homeworkAssignmentId.value = existing?.assignment_id ?? undefined
  homeworkVariantId.value = existing?.variant_id ?? undefined
  homeworkTitle.value = existing?.title ?? ''
  homeworkComment.value = existing?.comment ?? ''
  homeworkText.value = existing?.text ?? ''
  homeworkDueAt.value = existing?.due_at ? utcToLocalInput(existing.due_at) : ''
  homeworkStatus.value = (existing?.status as typeof homeworkStatus.value) ?? 'задано'
  homeworkAttachments.value = [...(existing?.attachments ?? [])]
  homeworkPendingFiles.value = []
  homeworkUploadError.value = ''
  homeworkError.value = ''
  homeworkOpen.value = true
  void loadHomeworkOptions()
}

function onHomeworkFilesSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  const valid = files.filter((file) => {
    if (file.size > 20 * 1024 * 1024) {
      homeworkUploadError.value = `Файл «${file.name}» больше 20 МБ`
      return false
    }
    return true
  })
  homeworkPendingFiles.value = [...homeworkPendingFiles.value, ...valid]
}

function removePendingHomeworkFile(index: number) {
  homeworkPendingFiles.value = homeworkPendingFiles.value.filter((_, i) => i !== index)
}

async function uploadPendingHomeworkAttachments(homeworkId: number) {
  if (!homeworkPendingFiles.value.length) return
  homeworkUploading.value = true
  try {
    for (const file of homeworkPendingFiles.value) {
      const uploaded = await calendarApi.uploadHomeworkAttachment(homeworkId, file)
      homeworkAttachments.value = [...homeworkAttachments.value, uploaded]
    }
    homeworkPendingFiles.value = []
  } finally {
    homeworkUploading.value = false
  }
}

async function deleteHomeworkAttachment(attachmentId: string) {
  const item = homeworkEditing.value
  if (!item) return
  homeworkDeletingAttachmentId.value = attachmentId
  try {
    await calendarApi.deleteHomeworkAttachment(item.id, attachmentId)
    homeworkAttachments.value = homeworkAttachments.value.filter(a => a.id !== attachmentId)
  } catch (error) {
    homeworkUploadError.value = apiErrorMessage(error, 'Не удалось удалить вложение')
  } finally {
    homeworkDeletingAttachmentId.value = null
  }
}

async function saveHomework() {
  const item = homeworkTarget.value
  if (!item?.event_id || !item.occurrence_start) return
  const assignmentId = homeworkAssignmentId.value ?? null
  const variantId = homeworkVariantId.value ?? null
  const title = homeworkTitle.value.trim()
  const textValue = homeworkText.value.trim()
  const commentValue = homeworkComment.value.trim()
  const dueAt = localInputToUtc(homeworkDueAt.value)
  if (assignmentId == null && variantId == null && !title && !textValue) {
    homeworkError.value = 'Выберите назначение или вариант либо укажите название'
    return
  }
  homeworkSaving.value = true
  homeworkError.value = ''
  homeworkUploadError.value = ''
  try {
    const body = {
      assignment_id: assignmentId,
      variant_id: variantId,
      title: title || null,
      comment: commentValue || null,
      text: textValue || null,
      due_at: dueAt,
      status: homeworkStatus.value
    }
    let saved: CalendarHomework
    if (homeworkEditing.value) {
      saved = await calendarApi.updateHomework(homeworkEditing.value.id, body)
    } else {
      saved = await calendarApi.createHomework(item.event_id, {
        occurrence_start: item.occurrence_start,
        ...body
      })
    }
    if (homeworkPendingFiles.value.length) {
      await uploadPendingHomeworkAttachments(saved.id)
    }
    toast.add({
      title: homeworkEditing.value ? 'Домашнее задание обновлено' : 'Домашнее задание добавлено',
      color: 'success'
    })
    homeworkOpen.value = false
    await loadCalendar()
  } catch (error) {
    homeworkError.value = apiErrorMessage(error, 'Не удалось сохранить домашнее задание')
  } finally {
    homeworkSaving.value = false
  }
}

async function deleteHomework(homeworkItem: CalendarHomework) {
  try {
    await calendarApi.removeHomework(homeworkItem.id)
    toast.add({ title: 'Домашнее задание удалено', color: 'success' })
    await loadCalendar()
  } catch (error) {
    toast.add({
      title: apiErrorMessage(error, 'Не удалось удалить домашнее задание'),
      color: 'error'
    })
  }
}

onMounted(async () => {
  if (isTeacher.value) {
    try {
      const [groupList, studentList] = await Promise.all([groupsApi.list(), usersApi.credentials()])
      groups.value = groupList
      students.value = studentList.items
    } catch (error) {
      errorMessage.value = apiErrorMessage(error, 'Не удалось загрузить список учеников и групп')
    }
  }
  await loadCalendar()
})
</script>

<template>
  <div class="mx-auto w-full max-w-7xl space-y-6 p-4 sm:p-6">
    <div class="flex flex-wrap items-end justify-between gap-4">
      <div>
        <p class="text-sm text-muted">
          Расписание, дедлайны и сдачи в одном месте
        </p>
        <h1 class="mt-1 text-2xl font-semibold capitalize text-highlighted">
          {{ monthLabel }}
        </h1>
      </div>
      <div class="flex items-center gap-2">
        <UButton
          label="Сегодня"
          color="neutral"
          variant="outline"
          @click="goToday"
        />
        <UButton
          icon="i-lucide-chevron-left"
          color="neutral"
          variant="outline"
          aria-label="Предыдущий месяц"
          @click="changeMonth(-1)"
        />
        <UButton
          icon="i-lucide-chevron-right"
          color="neutral"
          variant="outline"
          aria-label="Следующий месяц"
          @click="changeMonth(1)"
        />
        <USelectMenu
          v-model="selectedTypes"
          :items="eventTypeOptions"
          value-key="value"
          multiple
          placeholder="Все типы"
          icon="i-lucide-filter"
          class="w-44"
        />
        <UButton
          v-if="isTeacher"
          label="Добавить событие"
          icon="i-lucide-plus"
          color="primary"
          @click="startNewEvent"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
    />

    <div class="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
      <UCard
        :ui="{ body: 'p-0 sm:p-0' }"
        class="overflow-hidden"
      >
        <div class="grid grid-cols-7 border-b border-default bg-elevated/40">
          <div
            v-for="weekday in weekdays"
            :key="weekday"
            class="py-2 text-center text-xs font-medium text-muted"
          >
            {{ weekday }}
          </div>
        </div>
        <div class="grid grid-cols-7 border-l border-default">
          <button
            v-for="day in calendarDays"
            :key="localDateKey(day)"
            type="button"
            :class="dayClass(day)"
            @click="selectedDay = day"
          >
            <span
              :class="[
                'inline-flex size-7 items-center justify-center rounded-full text-sm',
                localDateKey(day) === todayKey ? 'bg-primary font-semibold text-white' : ''
              ]"
            >{{ day.getDate() }}</span>
            <div class="mt-1 space-y-1">
              <div
                v-for="item in itemsForDay(day).slice(0, 2)"
                :key="item.id"
                class="flex min-w-0 items-center gap-1 text-[10px] sm:text-xs"
              >
                <span :class="['size-1.5 shrink-0 rounded-full', colorClass(item.color)]" />
                <span class="truncate">{{ item.title }}</span>
              </div>
              <p
                v-if="itemsForDay(day).length > 2"
                class="pl-2 text-[10px] text-muted"
              >
                +{{ itemsForDay(day).length - 2 }} ещё
              </p>
            </div>
          </button>
        </div>
        <div
          v-if="loading"
          class="border-t border-default px-4 py-2 text-xs text-muted"
        >
          Обновляем календарь…
        </div>
      </UCard>

      <UCard>
        <template #header>
          <div>
            <p class="text-xs font-medium uppercase tracking-wide text-muted">
              План на день
            </p>
            <h2 class="mt-1 font-semibold capitalize text-highlighted">
              {{ selectedLabel }}
            </h2>
          </div>
        </template>
        <div
          v-if="!selectedItems.length"
          class="py-8 text-center"
        >
          <UIcon
            name="i-lucide-calendar-check"
            class="mx-auto size-8 text-dimmed"
          />
          <p class="mt-2 text-sm text-muted">
            На этот день событий нет
          </p>
          <UButton
            v-if="isTeacher"
            label="Запланировать событие"
            variant="link"
            class="mt-1"
            @click="startNewEvent"
          />
        </div>
        <div
          v-else
          class="space-y-3"
        >
          <article
            v-for="item in selectedItems"
            :key="item.id"
            class="rounded-xl border border-default p-3"
          >
            <div class="flex items-start gap-3">
              <span :class="['mt-1.5 size-2.5 shrink-0 rounded-full', colorClass(item.color)]" />
              <div class="min-w-0 flex-1">
                <div class="flex flex-wrap items-center gap-2">
                  <h3 class="min-w-0 break-words font-medium text-highlighted">
                    {{ item.title }}
                  </h3>
                  <UBadge
                    :label="item.event_type"
                    :color="eventTypeBadgeColor(item.event_type)"
                    variant="subtle"
                    size="xs"
                  />
                  <UBadge
                    v-if="item.kind === 'lesson' && recurrenceLabel(item)"
                    :label="recurrenceLabel(item) ?? undefined"
                    color="neutral"
                    variant="outline"
                    size="xs"
                  />
                  <UBadge
                    v-if="item.kind === 'lesson' && lessonTypeLabel(item.lesson_type)"
                    :label="lessonTypeLabel(item.lesson_type) ?? undefined"
                    color="neutral"
                    variant="outline"
                    size="xs"
                  />
                  <UBadge
                    v-if="item.kind === 'lesson' && lessonStatusLabel(item.lesson_status)"
                    :label="lessonStatusLabel(item.lesson_status) ?? undefined"
                    :color="lessonStatusColor(item.lesson_status)"
                    variant="subtle"
                    size="xs"
                  />
                  <UBadge
                    v-if="item.kind === 'lesson' && item.duration_minutes"
                    :label="`${item.duration_minutes} мин`"
                    color="neutral"
                    variant="outline"
                    size="xs"
                  />
                </div>
                <p class="mt-1 break-words text-xs text-muted">
                  {{ formatTime(item.start_time) }}<template v-if="item.end_time">
                    –{{ formatTime(item.end_time) }}
                  </template>
                  <template v-if="item.group_name">
                    · {{ item.group_name }}
                  </template>
                  <template v-if="item.student_name">
                    · {{ item.student_name }}
                  </template>
                </p>
                <div
                  v-if="item.soft_deadline || item.deadline || item.submitted_at"
                  class="mt-3 space-y-1 text-xs"
                >
                  <p
                    v-if="item.soft_deadline"
                    class="text-amber-600 dark:text-amber-400"
                  >
                    Мягкий срок: {{ formatDate(item.soft_deadline) }}
                  </p>
                  <p
                    v-if="item.deadline"
                    class="text-error"
                  >
                    Крайний срок: {{ formatDate(item.deadline) }}
                  </p>
                  <p
                    v-if="item.submitted_at"
                    class="text-success"
                  >
                    Сдано: {{ formatDate(item.submitted_at) }}
                  </p>
                  <p
                    v-if="item.submissions.length"
                    class="text-muted"
                  >
                    Сдали: {{ item.submissions.length }} учен.
                  </p>
                </div>
                <div
                  v-if="item.comment && richTextToText(item.comment).trim()"
                  class="mt-2 min-w-0"
                >
                  <div
                    class="task-content rich-text-content overflow-hidden text-sm leading-relaxed text-toned [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2] break-words"
                  >
                    <TaskHtml
                      v-if="looksLikeHtml(item.comment)"
                      :html="item.comment"
                    />
                    <p
                      v-else
                      class="whitespace-pre-wrap"
                    >
                      {{ item.comment }}
                    </p>
                  </div>
                  <UButton
                    label="Открыть комментарий"
                    variant="link"
                    size="xs"
                    class="mt-1 h-auto p-0"
                    @click="openCommentModal('event', item.comment)"
                  />
                </div>
                <div
                  v-if="item.kind === 'lesson' && item.homework.length"
                  class="mt-3 rounded-lg border border-default bg-elevated/40 p-2.5"
                >
                  <p class="text-xs font-medium text-muted">
                    Домашнее задание
                  </p>
                  <ul class="mt-1.5 space-y-2">
                    <li
                      v-for="homeworkItem in item.homework"
                      :key="homeworkItem.id"
                      class="flex flex-wrap items-start gap-2"
                    >
                      <UIcon
                        name="i-lucide-book-open-check"
                        class="mt-0.5 size-4 shrink-0 text-primary"
                      />
                      <div class="min-w-0 flex-1">
                        <UButton
                          v-if="calendarHomeworkHref(homeworkItem, isTeacher)"
                          :to="calendarHomeworkHref(homeworkItem, isTeacher) || undefined"
                          variant="link"
                          size="sm"
                          class="h-auto max-w-full whitespace-normal break-words p-0 text-left"
                          :label="calendarHomeworkTitle(homeworkItem)"
                        />
                        <span
                          v-else
                          class="block whitespace-normal break-words text-sm font-medium text-highlighted"
                        >
                          {{ calendarHomeworkTitle(homeworkItem) }}
                        </span>
                        <div class="mt-1 flex flex-wrap gap-1.5 text-xs text-muted">
                          <UBadge
                            v-if="homeworkItem.status"
                            :label="homeworkItem.status === 'проверено' ? 'Проверено' : homeworkItem.status === 'сдано' ? 'Сдано' : 'Задано'"
                            :color="homeworkItem.status === 'проверено' ? 'success' : homeworkItem.status === 'сдано' ? 'warning' : 'neutral'"
                            variant="subtle"
                            size="xs"
                          />
                          <span v-if="homeworkItem.due_at">Срок: {{ formatDateTime(homeworkItem.due_at) }}</span>
                        </div>
                        <div
                          v-if="homeworkItem.comment"
                          class="mt-0.5 min-w-0"
                        >
                          <div
                            v-if="looksLikeHtml(homeworkItem.comment)"
                            class="rich-text-content overflow-hidden text-xs text-muted [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2]"
                          >
                            <TaskHtml :html="homeworkItem.comment" />
                          </div>
                          <p
                            v-else
                            class="overflow-hidden whitespace-pre-wrap break-words text-xs text-muted [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2]"
                          >
                            {{ homeworkItem.comment }}
                          </p>
                          <UButton
                            label="Открыть комментарий"
                            variant="link"
                            size="xs"
                            class="mt-1 h-auto max-w-full whitespace-normal break-words p-0 text-xs"
                            @click="openCommentModal('homework', homeworkItem.comment)"
                          />
                        </div>
                      </div>
                      <div
                        v-if="isTeacher"
                        class="ml-auto flex shrink-0 gap-0.5"
                      >
                        <UButton
                          icon="i-lucide-pencil"
                          color="neutral"
                          variant="ghost"
                          size="xs"
                          aria-label="Изменить домашнее задание"
                          @click="openHomeworkModal(item, homeworkItem)"
                        />
                        <UButton
                          icon="i-lucide-x"
                          color="error"
                          variant="ghost"
                          size="xs"
                          aria-label="Удалить домашнее задание"
                          @click="deleteHomework(homeworkItem)"
                        />
                      </div>
                    </li>
                  </ul>
                </div>
                <div class="mt-3 flex flex-wrap gap-2">
                  <UButton
                    v-if="item.meeting_url"
                    :to="item.meeting_url"
                    target="_blank"
                    rel="noopener noreferrer"
                    label="Подключиться"
                    icon="i-lucide-video"
                    size="xs"
                    color="primary"
                    variant="soft"
                  />
                  <UButton
                    v-if="item.kind === 'assignment' && item.assignment_id"
                    :to="isTeacher ? '/dashboard/assignments' : `/dashboard/assignments/${item.assignment_id}`"
                    :label="isTeacher ? 'Открыть назначение' : 'Перейти к заданию'"
                    icon="i-lucide-arrow-up-right"
                    size="xs"
                    color="neutral"
                    variant="outline"
                  />
                  <UButton
                    v-if="isTeacher && item.kind === 'lesson'"
                    label="Добавить ДЗ"
                    icon="i-lucide-book-open-plus"
                    size="xs"
                    color="primary"
                    variant="soft"
                    @click="openHomeworkModal(item)"
                  />
                  <UButton
                    v-if="isTeacher && item.kind === 'lesson'"
                    label="Изменить"
                    icon="i-lucide-pencil"
                    size="xs"
                    color="neutral"
                    variant="ghost"
                    @click="requestEventAction(item, 'edit')"
                  />
                  <UButton
                    v-if="isTeacher && item.kind === 'lesson'"
                    label="Удалить"
                    icon="i-lucide-trash-2"
                    size="xs"
                    color="error"
                    variant="ghost"
                    @click="requestEventAction(item, 'delete')"
                  />
                </div>
                <div
                  v-if="isTeacher && item.submissions.length"
                  class="mt-3 border-t border-default pt-2"
                >
                  <p class="text-xs font-medium text-muted">
                    Отправка учениками
                  </p>
                  <p
                    v-for="submission in item.submissions"
                    :key="submission.student_id"
                    class="mt-1 text-xs text-toned"
                  >
                    {{ submission.student_name }} · {{ formatDate(submission.submitted_at) }}
                  </p>
                </div>
              </div>
            </div>
          </article>
        </div>
        <template #footer>
          <div class="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
            <span
              v-for="option in defaultEventTypes"
              :key="option.value"
              class="inline-flex items-center gap-1.5"
            >
              <i :class="['size-2 rounded-full', colorClass(option.color)]" />{{ option.label }}
            </span>
            <span class="ml-auto">{{ filteredItems.length }} из {{ items.length }}</span>
          </div>
        </template>
      </UCard>
    </div>

    <UModal
      v-model:open="formOpen"
      :title="editing ? 'Изменить событие' : 'Новое событие'"
      description="Запланируйте занятие, проверочную, ДЗ, тренажёр или своё событие."
      :ui="{ content: 'sm:max-w-xl' }"
    >
      <template #body>
        <div class="space-y-4">
          <UAlert
            v-if="formError"
            color="error"
            variant="subtle"
            :description="formError"
          />
          <UFormField
            label="Название"
            required
          >
            <UInput
              v-model="eventTitle"
              placeholder="Например, консультация или разбор домашнего задания"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Тип события"
            required
          >
            <USelectMenu
              v-model="eventType"
              :items="eventTypeOptions"
              value-key="value"
              create-item
              placeholder="Выберите или создайте тип"
              icon="i-lucide-tag"
              class="w-full"
              @create="createEventType"
              @update:model-value="onEventTypeChange"
            />
          </UFormField>
          <div
            v-if="isLessonEventType"
            class="grid gap-3 sm:grid-cols-3"
          >
            <UFormField label="Тип занятия">
              <USelect
                v-model="lessonType"
                :items="lessonTypeOptions"
                value-key="value"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Статус">
              <USelect
                v-model="lessonStatus"
                :items="lessonStatusOptions"
                value-key="value"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Длительность, мин">
              <UInput
                v-model.number="lessonDurationMinutes"
                type="number"
                min="1"
                max="600"
                class="w-full"
              />
            </UFormField>
          </div>
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField
              label="Начало"
              required
            >
              <UInput
                v-model="eventStart"
                type="datetime-local"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Окончание">
              <UInput
                v-model="eventEnd"
                type="datetime-local"
                class="w-full"
              />
            </UFormField>
          </div>
          <UCheckbox
            v-if="!editing || editingScope === 'series'"
            v-model="repeatEnabled"
            label="Повторять событие"
          />
          <div
            v-if="repeatEnabled && (!editing || editingScope === 'series')"
            class="space-y-3 rounded-xl border border-default p-3"
          >
            <div class="grid gap-3 sm:grid-cols-2">
              <UFormField label="Повторять каждые">
                <UInput
                  v-model.number="recurrenceInterval"
                  type="number"
                  min="1"
                  max="365"
                  class="w-full"
                />
              </UFormField>
              <UFormField label="Период">
                <USelectMenu
                  v-model="recurrenceUnit"
                  :items="recurrenceUnitOptions"
                  value-key="value"
                  class="w-full"
                />
              </UFormField>
            </div>
            <div class="flex flex-wrap gap-2">
              <UButton
                label="До даты"
                :color="recurrenceEndMode === 'until' ? 'primary' : 'neutral'"
                :variant="recurrenceEndMode === 'until' ? 'solid' : 'outline'"
                @click="recurrenceEndMode = 'until'"
              />
              <UButton
                label="По числу событий"
                :color="recurrenceEndMode === 'count' ? 'primary' : 'neutral'"
                :variant="recurrenceEndMode === 'count' ? 'solid' : 'outline'"
                @click="recurrenceEndMode = 'count'"
              />
            </div>
            <UFormField
              v-if="recurrenceEndMode === 'until'"
              label="Повторять до"
              required
            >
              <UInput
                v-model="recurrenceUntil"
                type="date"
                class="w-full"
              />
            </UFormField>
            <UFormField
              v-else
              label="Всего событий, включая первое"
              required
            >
              <UInput
                v-model.number="recurrenceCount"
                type="number"
                min="1"
                max="1000"
                class="w-full"
              />
            </UFormField>
          </div>
          <template v-if="!editing">
            <UFormField label="Для кого">
              <div class="flex gap-2">
                <UButton
                  label="Группа"
                  icon="i-lucide-users-round"
                  :color="targetKind === 'group' ? 'primary' : 'neutral'"
                  :variant="targetKind === 'group' ? 'solid' : 'outline'"
                  @click="targetKind = 'group'"
                />
                <UButton
                  label="Ученик"
                  icon="i-lucide-user-round"
                  :color="targetKind === 'student' ? 'primary' : 'neutral'"
                  :variant="targetKind === 'student' ? 'solid' : 'outline'"
                  @click="targetKind = 'student'"
                />
              </div>
            </UFormField>
            <UFormField
              v-if="targetKind === 'group'"
              label="Группа"
              required
            >
              <USelectMenu
                v-model="groupId"
                :items="groupOptions"
                value-key="value"
                placeholder="Выберите группу"
                class="w-full"
              />
            </UFormField>
            <UFormField
              v-else
              label="Ученик"
              required
            >
              <USelectMenu
                v-model="studentId"
                :items="studentOptions"
                value-key="value"
                placeholder="Выберите ученика"
                class="w-full"
              />
            </UFormField>
          </template>
          <p
            v-else
            class="text-sm text-muted"
          >
            {{ editing.group_name ? `Группа: ${editing.group_name}` : `Ученик: ${editing.student_name}` }}
          </p>
          <UFormField label="Ссылка для подключения">
            <UInput
              v-model="meetingUrl"
              type="url"
              placeholder="https://…"
              icon="i-lucide-link"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Комментарий"
            help="Можно использовать форматирование, списки, формулы, таблицы и изображения"
          >
            <RichTextEditor
              v-model="comment"
              :max-length="5000"
              placeholder="Что подготовить к событию"
              aria-label="Комментарий к событию"
            />
          </UFormField>
          <UFormField label="Цвет в календаре">
            <div class="flex flex-wrap gap-2">
              <UButton
                v-for="option in colorOptions"
                :key="option.value"
                :aria-label="option.label"
                :icon="color === option.value ? 'i-lucide-check' : undefined"
                :class="option.swatch"
                color="neutral"
                variant="solid"
                size="sm"
                @click="color = option.value"
              />
            </div>
          </UFormField>
        </div>
      </template>
      <template #footer>
        <div class="flex w-full items-center justify-between">
          <UButton
            v-if="editing"
            :label="editingScope === 'occurrence' || !editing.recurrence_unit ? 'Удалить событие' : 'Удалить серию'"
            icon="i-lucide-trash-2"
            color="error"
            variant="ghost"
            :loading="deleting"
            @click="deleteEvent"
          />
          <span v-else />
          <div class="flex gap-2">
            <UButton
              label="Отмена"
              color="neutral"
              variant="ghost"
              @click="formOpen = false"
            />
            <UButton
              :label="editing ? 'Сохранить' : 'Добавить'"
              icon="i-lucide-check"
              color="primary"
              :loading="saving"
              @click="saveEvent"
            />
          </div>
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="scopeDialogOpen"
      :title="scopeAction === 'edit' ? 'Что изменить?' : 'Что удалить?'"
      description="Выберите, применить действие к одному событию или ко всей последовательности."
      :ui="{ content: 'sm:max-w-md' }"
    >
      <template #body>
        <p class="text-sm text-muted">
          {{ scopeTarget?.title }} · {{ formatDate(scopeTarget?.start_time) }}
        </p>
        <div class="mt-4 grid gap-2">
          <UButton
            :label="scopeAction === 'edit' ? 'Только это событие' : 'Удалить только это событие'"
            color="primary"
            variant="outline"
            @click="chooseEventScope('occurrence')"
          />
          <UButton
            :label="scopeAction === 'edit' ? 'Всю последовательность' : 'Удалить всю последовательность'"
            color="primary"
            @click="chooseEventScope('series')"
          />
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="commentModalOpen"
      :title="commentModalTitle"
      :description="commentModalTitle"
      :ui="{ content: 'sm:max-w-2xl' }"
    >
      <template #body>
        <div class="max-h-[60vh] overflow-y-auto break-words pr-1">
          <div
            v-if="commentModalHtml"
            class="task-content rich-text-content text-sm leading-relaxed text-highlighted"
          >
            <TaskHtml :html="commentModalHtml" />
          </div>
          <p
            v-else
            class="whitespace-pre-wrap break-words text-sm leading-relaxed text-highlighted"
          >
            {{ commentModalText }}
          </p>
        </div>
      </template>
      <template #footer>
        <div class="flex w-full justify-end">
          <UButton
            label="Закрыть"
            color="neutral"
            variant="outline"
            @click="commentModalOpen = false"
          />
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="homeworkOpen"
      :title="homeworkEditing ? 'Изменить домашнее задание' : 'Добавить домашнее задание'"
      description="ДЗ привязано к конкретному занятию и не повторяется вместе с серией."
      :ui="{ content: 'sm:max-w-lg' }"
    >
      <template #body>
        <div class="space-y-4">
          <UAlert
            v-if="homeworkError"
            color="error"
            variant="subtle"
            :description="homeworkError"
          />
          <div
            v-if="homeworkTarget"
            class="rounded-lg border border-default bg-elevated/40 p-3 text-sm"
          >
            <p class="font-medium text-highlighted">
              {{ homeworkTarget.title }}
            </p>
            <p class="mt-1 text-muted">
              {{ homeworkTargetLabel }}
            </p>
          </div>
          <UFormField
            label="Назначение"
            help="Показываются назначения для цели этого занятия. Ученик откроет назначение и увидит дедлайн."
          >
            <USelectMenu
              v-model="homeworkAssignmentId"
              :items="homeworkAssignmentOptions"
              :loading="homeworkLoading"
              value-key="value"
              clear
              placeholder="Выберите назначение"
              icon="i-lucide-clipboard-list"
              :search-input="{ placeholder: 'Название, группа или ученик…' }"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Или личный вариант"
            help="Ссылка на вариант видна только преподавателю."
          >
            <USelectMenu
              v-model="homeworkVariantId"
              :items="homeworkVariantOptions"
              :loading="homeworkLoading"
              value-key="value"
              clear
              placeholder="Выберите личный вариант"
              icon="i-lucide-file-stack"
              :search-input="{ placeholder: 'Название варианта…' }"
              class="w-full"
            />
          </UFormField>
          <div class="grid gap-3 sm:grid-cols-2">
            <UFormField label="Статус">
              <USelect
                v-model="homeworkStatus"
                :items="homeworkStatusOptions"
                value-key="value"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Срок сдачи">
              <UInput
                v-model="homeworkDueAt"
                type="datetime-local"
                class="w-full"
              />
            </UFormField>
          </div>
          <UFormField
            label="Название"
            hint="необязательно"
          >
            <UInput
              v-model="homeworkTitle"
              maxlength="200"
              placeholder="Например, повторить тему «Графы»"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Текст задания"
            hint="необязательно"
          >
            <UTextarea
              v-model="homeworkText"
              :rows="3"
              maxlength="10000"
              placeholder="Что нужно сделать"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Комментарий"
            hint="необязательно"
          >
            <RichTextEditor
              v-model="homeworkComment"
              :max-length="5000"
              placeholder="Комментарий к домашнему заданию"
              aria-label="Комментарий к домашнему заданию"
            />
          </UFormField>

          <div class="space-y-2">
            <p class="text-sm font-medium text-highlighted">
              Вложения
            </p>
            <p class="text-xs text-muted">
              Файлы до 20 МБ.
            </p>
            <div
              v-for="attachment in homeworkAttachments"
              :key="attachment.id"
              class="flex items-center gap-2 rounded-lg border border-default px-3 py-2"
            >
              <UIcon
                name="i-lucide-paperclip"
                class="size-4 shrink-0 text-muted"
              />
              <a
                :href="attachment.url"
                target="_blank"
                rel="noopener"
                class="min-w-0 flex-1 truncate text-sm text-primary hover:underline"
              >
                {{ attachment.filename }}
              </a>
              <UButton
                icon="i-lucide-x"
                color="error"
                variant="ghost"
                size="xs"
                :loading="homeworkDeletingAttachmentId === attachment.id"
                aria-label="Удалить вложение"
                @click="deleteHomeworkAttachment(attachment.id)"
              />
            </div>
            <div
              v-for="(file, index) in homeworkPendingFiles"
              :key="`${file.name}-${index}`"
              class="flex items-center gap-2 rounded-lg border border-dashed border-default px-3 py-2"
            >
              <UIcon
                name="i-lucide-file"
                class="size-4 shrink-0 text-muted"
              />
              <span class="min-w-0 flex-1 truncate text-sm text-muted">{{ file.name }}</span>
              <UButton
                icon="i-lucide-x"
                color="neutral"
                variant="ghost"
                size="xs"
                aria-label="Убрать файл"
                @click="removePendingHomeworkFile(index)"
              />
            </div>
            <UAlert
              v-if="homeworkUploadError"
              color="warning"
              variant="subtle"
              :description="homeworkUploadError"
            />
            <div class="flex items-center gap-2">
              <input
                ref="homeworkFileInput"
                type="file"
                multiple
                class="hidden"
                @change="onHomeworkFilesSelected"
              >
              <UButton
                label="Добавить файл"
                icon="i-lucide-paperclip"
                color="neutral"
                variant="outline"
                size="sm"
                @click="homeworkFileInput?.click()"
              />
              <span
                v-if="homeworkUploading"
                class="text-xs text-muted"
              >
                Загрузка...
              </span>
            </div>
          </div>

          <p class="text-xs text-muted">
            Можно выбрать назначение или личный вариант. Если ничего не выбрано,
            укажите название или текст — это будет видно ученикам.
          </p>
        </div>
      </template>
      <template #footer>
        <div class="flex w-full justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="homeworkOpen = false"
          />
          <UButton
            :label="homeworkEditing ? 'Сохранить' : 'Добавить'"
            icon="i-lucide-check"
            color="primary"
            :loading="homeworkSaving"
            @click="saveHomework"
          />
        </div>
      </template>
    </UModal>
  </div>
</template>
