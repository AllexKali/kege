<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  AttemptDetail,
  StudentAnalytics,
  StudentAnalyticsAttempt,
  StudentTaskStat,
  StudentTasksAnalytics,
  Subject,
  StudentJournal,
  StudentReportCreate,
  StudentReportListItem,
  JournalSection,
  CalendarItem
} from '~/types/api'

import {
  CHART_COLORS,
  barChartOptions,
  doughnutChartOptions,
  formatMinutes,
  lineChartOptions
} from '~/utils/charts'
import {
  assignmentModeLabel,
  attemptDurationMinutes,
  attemptStatusColor,
  attemptStatusLabel,
  attemptStatusTitle,
  averageStatEligibleFinishedDuration,
  homeworkOnTimeCount,
  presentHomeworkStatus,
  presentJournalResult
} from '~/utils/attemptStats'
import { formatDateTime, parseUtc } from '~/utils/datetime'
import { gradeColor } from '~/utils/gradeColor'
import { plainTextToHtml } from '~/utils/richText'
import { subjectName } from '~/utils/subjects'
import { calendarEndExclusive, defaultStudentJournalPeriod, previousJournalPeriod } from '~/utils/studentJournal'
import {
  compareSortValues,
  parseSortOption,
  sortByPreference,
  sortOptionValue,
  stableSorted
} from '~/utils/presentationSort'
import { useSortPreference } from '~/composables/useSortPreference'
import TutorStudentBlock from '~/components/tutor/TutorStudentBlock.vue'

definePageMeta({ title: 'Ученик', roles: ['teacher', 'admin'] })

const route = useRoute()
const analyticsApi = useAnalyticsApi()
const attemptsApi = useAttemptsApi()
const subjectsApi = useSubjectsApi()
const toast = useToast()
const journalApi = useStudentReportsApi()
const calendarApi = useCalendarApi()

const studentId = computed(() => String(route.params.id ?? ''))
const student = ref<StudentAnalytics | null>(null)
const taskStats = ref<StudentTasksAnalytics | null>(null)
const subjectCatalog = ref<Subject[]>([])
const loading = ref(false)
const errorMessage = ref('')
const selectedSubject = ref('all')
const chartsVisible = ref(false)
// Автообновление активной попытки во время контрольной: раз в 5 минут.
let refreshTimer: ReturnType<typeof setInterval> | null = null

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewTitle = ref('Разбор попытки')

const { from: defaultJournalFrom, to: defaultJournalTo } = defaultStudentJournalPeriod()
const journalFrom = ref(defaultJournalFrom)
const journalTo = ref(defaultJournalTo)
const journal = ref<StudentJournal | null>(null)
const previousJournal = ref<StudentJournal | null>(null)
const journalLoading = ref(false)
const journalError = ref('')
const calendarLessons = ref<CalendarItem[]>([])
const scaleMin = ref(1)
const scaleMax = ref(5)
const messageDraft = ref('')
const reports = ref<StudentReportListItem[]>([])
const reportToken = ref('')
const reportExpiry = ref('')
const reportSections = ref<Record<JournalSection, boolean>>({
  results: true, task_numbers: true, dynamics: true, homework: true,
  durations: true, attendance: true, lesson_work: true, lesson_grades: true, parent_message: true
})
const reportBusy = ref(false)
const reportOrigin = import.meta.client ? window.location.origin : ''
const journalSections: { key: JournalSection, label: string }[] = [
  { key: 'results', label: 'Результаты вариантов' },
  { key: 'task_numbers', label: 'Номера заданий' },
  { key: 'dynamics', label: 'Динамика' },
  { key: 'homework', label: 'Домашние задания и сроки' },
  { key: 'attendance', label: 'Посещение' },
  { key: 'lesson_work', label: 'Работа на занятиях' },
  { key: 'lesson_grades', label: 'Оценки за занятия (колонки)' },
  { key: 'parent_message', label: 'Сообщение родителю' }
]

function previousPeriod() {
  return previousJournalPeriod(journalFrom.value, journalTo.value)
}

function lessonRecord(item: CalendarItem) {
  return journal.value?.attendance.find(record =>
    record.calendar_event_id === item.event_id && record.occurrence_start === item.occurrence_start
  )
}

function parseGrade(value: unknown): number | null {
  if (value === '' || value == null) {
    return null
  }
  const parsed = Number(value)
  return Number.isNaN(parsed) ? null : parsed
}

function gradeInputStyle(lesson: CalendarItem) {
  const grade = lessonRecord(lesson)?.grade ?? null
  const color = gradeColor(grade, scaleMin.value, scaleMax.value)
  return color ? { color, fontWeight: '600' } : undefined
}

const dailyDynamics = computed(() => journal.value?.daily_dynamics ?? [])
const dailyDynamicsMax = computed(() =>
  Math.max(
    1,
    ...dailyDynamics.value.map(point => Math.max(point.tasks_solved, point.tasks_correct))
  )
)

function dailyBarHeight(value: number, max: number): string {
  if (value <= 0) {
    return '0px'
  }
  const safeMax = Math.max(1, max)
  const px = Math.round((value / safeMax) * 90)
  return `${Math.max(4, px)}px`
}

async function loadJournal() {
  if (!studentId.value) return
  journalLoading.value = true
  journalError.value = ''
  try {
    const previous = previousPeriod()
    const calendarToForApi = calendarEndExclusive(journalTo.value)
    const [current, old, lessons, reportList] = await Promise.all([
      journalApi.journal(studentId.value, journalFrom.value, journalTo.value),
      journalApi.journal(studentId.value, previous.from, previous.to),
      calendarApi.list(journalFrom.value, calendarToForApi),
      journalApi.reports(studentId.value)
    ])
    // Нормализация имён колонок оценок (backend: grade_columns/grade_cells).
    const lw = current.lesson_work
    if (lw) {
      if (!lw.grade_columns && lw.columns) lw.grade_columns = lw.columns
      if (!lw.grade_cells && lw.cells) lw.grade_cells = lw.cells
    }
    const prevLw = old.lesson_work
    if (prevLw) {
      if (!prevLw.grade_columns && prevLw.columns) prevLw.grade_columns = prevLw.columns
      if (!prevLw.grade_cells && prevLw.cells) prevLw.grade_cells = prevLw.cells
    }
    journal.value = current
    previousJournal.value = old
    scaleMin.value = current.lesson_work.scale.min
    scaleMax.value = current.lesson_work.scale.max
    messageDraft.value = current.parent_message ?? ''
    const groupIds = new Set((student.value?.groups ?? []).map(group => group.id))
    calendarLessons.value = lessons.filter(item =>
      item.kind === 'lesson'
      && item.event_id != null
      && (item.student_id === studentId.value || (item.group_id != null && groupIds.has(item.group_id)))
    )
    reports.value = reportList
  } catch (err) {
    journalError.value = apiErrorMessage(err, 'Не удалось загрузить журнал')
  } finally {
    journalLoading.value = false
  }
}

async function saveScale() {
  try {
    await journalApi.saveScale(scaleMin.value, scaleMax.value)
    toast.add({ title: 'Шкала сохранена', color: 'success' })
  } catch (err) { toast.add({ title: 'Не удалось сохранить шкалу', description: apiErrorMessage(err), color: 'error' }) }
}

async function saveMessage() {
  try {
    await journalApi.message(studentId.value, messageDraft.value)
    if (journal.value) journal.value.parent_message = messageDraft.value
    toast.add({ title: 'Сообщение обновлено', color: 'success' })
  } catch (err) { toast.add({ title: 'Не удалось сохранить сообщение', description: apiErrorMessage(err), color: 'error' }) }
}

async function saveLesson(item: CalendarItem, attendance: string, grade: number | null) {
  if (!item.event_id || !item.occurrence_start) return
  try {
    await journalApi.lesson(studentId.value, item.event_id, {
      occurrence_start: item.occurrence_start,
      attendance: attendance as 'present' | 'absent' | 'late' | 'excused' | 'sick' | 'not_marked',
      grade
    })
    await loadJournal()
    toast.add({ title: 'Запись занятия сохранена', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось сохранить запись занятия',
      description: apiErrorMessage(err),
      color: 'error'
    })
  }
}

async function createReport() {
  reportBusy.value = true
  try {
    const body: StudentReportCreate = {
      period_from: journalFrom.value,
      period_to: journalTo.value,
      expires_at: reportExpiry.value ? new Date(`${reportExpiry.value}T23:59:59`).toISOString() : null,
      sections_visibility: reportSections.value
    }
    const created = await journalApi.createReport(studentId.value, body)
    reportToken.value = created.token
    reports.value = await journalApi.reports(studentId.value)
  } catch (err) {
    toast.add({ title: 'Не удалось создать отчёт', description: apiErrorMessage(err), color: 'error' })
  } finally {
    reportBusy.value = false
  }
}

function isReportExpired(report: StudentReportListItem): boolean {
  const expiresAt = parseUtc(report.expires_at)
  return !!expiresAt && expiresAt.getTime() <= Date.now()
}

function isReportActive(report: StudentReportListItem): boolean {
  return !report.revoked_at && !isReportExpired(report)
}

async function revokeReport(report: StudentReportListItem) {
  try {
    await journalApi.revokeReport(studentId.value, report.id)
    reports.value = await journalApi.reports(studentId.value)
    toast.add({ title: 'Ссылка отозвана', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось отозвать ссылку',
      description: apiErrorMessage(err),
      color: 'error'
    })
  }
}

async function hideReport(report: StudentReportListItem) {
  if (!confirm('Удалить ссылку из списка? Сама ссылка перестанет отображаться в журнале.')) {
    return
  }
  try {
    await journalApi.hideReport(studentId.value, report.id)
    reports.value = await journalApi.reports(studentId.value)
    toast.add({ title: 'Ссылка удалена из списка', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось удалить ссылку',
      description: apiErrorMessage(err),
      color: 'error'
    })
  }
}

async function copyNewReportLink(report: StudentReportListItem) {
  try {
    const body: StudentReportCreate = {
      period_from: report.period_from,
      period_to: report.period_to,
      expires_at: report.expires_at,
      sections_visibility: report.sections_visibility ?? reportSections.value
    }
    const created = await journalApi.createReport(studentId.value, body)
    reportToken.value = created.token
    reports.value = await journalApi.reports(studentId.value)
    await navigator.clipboard.writeText(`${window.location.origin}/report/${created.token}`)
    toast.add({ title: 'Новая ссылка создана и скопирована', color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось создать новую ссылку',
      description: apiErrorMessage(err),
      color: 'error'
    })
  }
}

// Подтверждение отзыва ссылки перед необратимым действием.
const revokeConfirmOpen = ref(false)
const pendingRevokeReport = ref<StudentReportListItem | null>(null)

function requestRevokeReport(report: StudentReportListItem) {
  pendingRevokeReport.value = report
  revokeConfirmOpen.value = true
}

async function confirmRevokeReport() {
  const report = pendingRevokeReport.value
  revokeConfirmOpen.value = false
  pendingRevokeReport.value = null
  if (report) {
    await revokeReport(report)
  }
}

/** Русская плюрализация для сводок в заголовках accordion. */
function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) {
    return `${count} ${one}`
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) {
    return `${count} ${few}`
  }
  return `${count} ${many}`
}

const journalAccordionOpen = ref<string[]>(['results', 'dynamics'])

/**
 * Пункты журнала: открыты «Результаты за период» и «Динамика», остальные
 * свёрнуты. Разделы без содержимого не показываются (попытки — всегда).
 * Сводные значения уже посчитаны в payload и не пересчитываются.
 */
const journalAccordionItems = computed(() => {
  const current = journal.value
  if (!current) {
    return []
  }
  const items = [
    {
      value: 'results',
      slot: 'results',
      label: `Результаты за период · ${plural(current.results.length, 'вариант', 'варианта', 'вариантов')}`
    },
    {
      value: 'dynamics',
      slot: 'dynamics',
      label: `Динамика · ${plural(dailyDynamics.value.length, 'день', 'дня', 'дней')}`
    }
  ]
  if (current.task_activity?.length) {
    items.push({
      value: 'task_activity',
      slot: 'task_activity',
      label: `Решённые задания по датам · ${current.task_activity.length}`
    })
  }
  if (current.task_numbers.length) {
    items.push({
      value: 'task_numbers',
      slot: 'task_numbers',
      label: `Номера заданий · ${current.task_numbers.length}`
    })
  }
  if (current.homework.length) {
    items.push({
      value: 'homework',
      slot: 'homework',
      label: `Домашние задания · ${current.homework.length}`
    })
  }
  items.push(
    { value: 'lesson_work', slot: 'lesson_work', label: 'Занятия и ручные записи' },
    { value: 'reports', slot: 'reports', label: 'Отчёты для родителя' },
    {
      value: 'attempts',
      slot: 'attempts',
      label: `История попыток · ${filteredAttempts.value.length}`
    }
  )
  return items
})

async function copyReportLink() {
  if (reportToken.value) await navigator.clipboard.writeText(`${window.location.origin}/report/${reportToken.value}`)
}

function reportStatus(report: StudentReportListItem) {
  if (report.revoked_at) return 'Отозван'
  if (isReportExpired(report)) return 'Истёк'
  return 'Активен'
}

function formatDate(value?: string | null) {
  if (!value) return '—'
  const date = new Date(`${value}T00:00:00`)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleDateString('ru-RU')
}

const subjectCodes = computed(() => {
  const codes = new Set<string>()
  for (const attempt of student.value?.attempts ?? []) {
    if (attempt.subject) {
      codes.add(attempt.subject)
    }
  }
  for (const task of taskStats.value?.tasks ?? []) {
    codes.add(task.subject)
  }
  return [...codes].sort()
})

const subjectOptions = computed(() => [
  { value: 'all', label: 'Все предметы' },
  ...subjectCodes.value.map(code => ({
    value: code,
    label: subjectName(code, subjectCatalog.value)
  }))
])

const filteredAttempts = computed(() =>
  (student.value?.attempts ?? []).filter(
    attempt => selectedSubject.value === 'all' || attempt.subject === selectedSubject.value
  )
)

/**
 * Учитываемые в статистике попытки с баллом (завершённые попытки и черновики тренажёра),
 * по возрастанию даты — для линейного графика. Незавершённые проверочные не входят.
 */
const scoredAttempts = computed(() =>
  filteredAttempts.value
    .filter(attempt => attempt.stat_eligible && attempt.score != null)
    .slice()
    .sort((a, b) => String(a.finished_at ?? a.started_at ?? '').localeCompare(String(b.finished_at ?? b.started_at ?? '')))
)

const filteredTasks = computed(() =>
  (taskStats.value?.tasks ?? []).filter(
    task => selectedSubject.value === 'all' || task.subject === selectedSubject.value
  )
)

// Presentation-only сортировка истории попыток по дате (сначала новые по умолчанию).
type StudentAttemptsSortField = 'date'
const studentAttemptsSort = useSortPreference<StudentAttemptsSortField>(
  'analytics:v1:student:attempts-table',
  ['date'],
  { field: 'date', direction: 'desc' }
)
const STUDENT_ATTEMPTS_SORT_OPTIONS = [
  { label: 'Сначала новые', value: 'date:desc' },
  { label: 'Сначала старые', value: 'date:asc' }
]
function setStudentAttemptsSort(value: string) {
  studentAttemptsSort.value = parseSortOption<StudentAttemptsSortField>(
    value,
    ['date'],
    { field: 'date', direction: 'desc' }
  )
}
const sortedFilteredAttempts = computed(() =>
  stableSorted(filteredAttempts.value, (a, b) =>
    compareSortValues(
      a.finished_at ?? a.started_at ?? '',
      b.finished_at ?? b.started_at ?? '',
      studentAttemptsSort.value.direction
    )
  )
)

// Presentation-only сортировка заданий на графиках: отдельные refs/ключи на виджет.
type StudentTasksSortField = 'number' | 'value'
const studentTaskScoreSort = useSortPreference<StudentTasksSortField>(
  'analytics:v1:student:task-score-chart',
  ['number', 'value'],
  { field: 'number', direction: 'asc' }
)
const STUDENT_TASK_SCORE_SORT_OPTIONS = [
  { label: 'По номеру', value: 'number:asc' },
  { label: 'По значению ↑', value: 'value:asc' },
  { label: 'По значению ↓', value: 'value:desc' }
]
function setStudentTaskScoreSort(value: string) {
  studentTaskScoreSort.value = parseSortOption<StudentTasksSortField>(
    value,
    ['number', 'value'],
    { field: 'number', direction: 'asc' }
  )
}
const sortedFilteredTasks = computed(() =>
  sortByPreference(filteredTasks.value, studentTaskScoreSort.value, {
    number: task => task.task_number,
    value: task => task.score_ratio_percent
  })
)

const studentTaskStatusSort = useSortPreference<StudentTasksSortField>(
  'analytics:v1:student:task-status-chart',
  ['number', 'value'],
  { field: 'number', direction: 'asc' }
)
const STUDENT_TASK_STATUS_SORT_OPTIONS = [
  { label: 'По номеру', value: 'number:asc' },
  { label: 'По значению ↑', value: 'value:asc' },
  { label: 'По значению ↓', value: 'value:desc' }
]
function setStudentTaskStatusSort(value: string) {
  studentTaskStatusSort.value = parseSortOption<StudentTasksSortField>(
    value,
    ['number', 'value'],
    { field: 'number', direction: 'asc' }
  )
}
const sortedFilteredTasksByStatus = computed(() =>
  sortByPreference(filteredTasks.value, studentTaskStatusSort.value, {
    number: task => task.task_number,
    value: task => task.score_ratio_percent
  })
)

const hasTestScores = computed(
  () => scoredAttempts.value.some(attempt => attempt.test_score != null)
)

function average(values: number[]): number | null {
  if (!values.length) {
    return null
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length
}

const averagePrimary = computed(() =>
  average(
    scoredAttempts.value
      .map(attempt => attempt.score)
      .filter((value): value is number => value != null)
  )
)

const averageTest = computed(() =>
  average(
    scoredAttempts.value
      .map(attempt => attempt.test_score)
      .filter((value): value is number => value != null)
  )
)

const averageDuration = computed(() =>
  averageStatEligibleFinishedDuration(filteredAttempts.value)
)

function homeworkView(item: StudentJournal['homework'][number]) {
  return presentHomeworkStatus(item)
}

function attendanceLabel(value: string): string {
  return {
    'present': 'Был',
    'был': 'Был',
    'absent': 'Отсутствовал',
    'не был': 'Отсутствовал',
    'late': 'Опоздал',
    'excused': 'Уважительная причина',
    'предупредил_уважительная_причина': 'Уважительная причина',
    'sick': 'Болеет',
    'болеет': 'Болеет',
    'not_marked': 'Не отмечен',
    'не отмечен': 'Не отмечен'
  }[value] ?? value
}

function attendanceColor(value: string): 'success' | 'error' | 'warning' | 'info' | 'neutral' {
  if (value === 'present' || value === 'был') return 'success'
  if (value === 'late') return 'warning'
  if (value === 'absent' || value === 'не был') return 'error'
  if (value === 'excused' || value === 'предупредил_уважительная_причина') return 'info'
  if (value === 'sick' || value === 'болеет') return 'warning'
  return 'neutral'
}

function formatMetric(value: number | null, digits = 1): string {
  if (value == null || !Number.isFinite(value)) return '—'
  const rounded = Math.round(value * 10) / 10
  return Number.isInteger(rounded) ? String(rounded) : rounded.toLocaleString('ru-RU', { minimumFractionDigits: 0, maximumFractionDigits: digits })
}

function averageNumbers(values: Array<number | null | undefined>): number | null {
  const nums = values.filter((value): value is number => typeof value === 'number' && Number.isFinite(value))
  if (!nums.length) return null
  return nums.reduce((sum, value) => sum + value, 0) / nums.length
}

function averageLessonGrade(source: StudentJournal | null | undefined): number | null {
  return averageNumbers((source?.lesson_work?.records ?? []).map(record => record.grade))
}

function averagePrimaryFromResults(source: Pick<StudentJournal, 'results'> | null | undefined): number | null {
  return averageNumbers((source?.results ?? []).map(result => result.score))
}

function deltaLabel(current: number | null, previous: number | null): string {
  if (current == null || previous == null) return 'нет данных'
  const delta = Math.round((current - previous) * 10) / 10
  if (Math.abs(delta) < 0.05) return '0'
  const sign = delta > 0 ? '+' : ''
  return `${sign}${formatMetric(delta)}`
}

function deltaColor(current: number | null, previous: number | null): 'success' | 'error' | 'neutral' {
  if (current == null || previous == null) return 'neutral'
  const delta = current - previous
  if (Math.abs(delta) < 0.05) return 'neutral'
  return delta > 0 ? 'success' : 'error'
}

const journalAvgGrade = computed(() => averageLessonGrade(journal.value))
const previousJournalAvgGrade = computed(() => averageLessonGrade(previousJournal.value))
const journalAvgPrimary = computed(() => averagePrimaryFromResults(journal.value))
const previousJournalAvgPrimary = computed(() => averagePrimaryFromResults(previousJournal.value))

/** Старые plain-text сообщения сохраняются как HTML-абзацы в редакторе. */
const messageEditorModel = computed({
  get: () => plainTextToHtml(messageDraft.value),
  set: (value: string) => { messageDraft.value = value }
})

function attemptDuration(attempt: StudentAnalyticsAttempt): string {
  return formatMinutes(attemptDurationMinutes(attempt.execution_time_minutes, attempt.is_finished))
}

function attemptDurationTitle(attempt: StudentAnalyticsAttempt): string {
  return attempt.is_finished
    ? 'Длительность = finished_at − started_at; только завершённые попытки'
    : 'Незавершённая попытка: длительность показывается только для завершённых попыток'
}

function scoreLabel(value: number | null): string {
  return value == null
    ? '—'
    : value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
}

const averagePrimaryLabel = computed(() => scoreLabel(averagePrimary.value))
const averageTestLabel = computed(() => scoreLabel(averageTest.value))
const averageDurationLabel = computed(() => formatMinutes(averageDuration.value))

const scoreTimelineData = computed<ChartData<'line'>>(() => {
  const datasets: ChartData<'line'>['datasets'] = [{
    label: 'Первичный балл',
    data: scoredAttempts.value.map(attempt => attempt.score),
    borderColor: CHART_COLORS.primary,
    backgroundColor: CHART_COLORS.primary,
    tension: 0.3,
    spanGaps: true,
    yAxisID: 'y'
  }]
  if (hasTestScores.value) {
    datasets.push({
      label: 'Тестовый балл',
      data: scoredAttempts.value.map(attempt => attempt.test_score),
      borderColor: CHART_COLORS.purple,
      backgroundColor: CHART_COLORS.purple,
      tension: 0.3,
      spanGaps: true,
      yAxisID: 'y1'
    })
  }
  return {
    labels: scoredAttempts.value.map((attempt) => {
      const date = parseUtc(attempt.finished_at ?? attempt.started_at)
      return date
        ? date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })
        : '—'
    }),
    datasets
  }
})

function taskLabel(task: StudentTaskStat): string {
  const prefix = selectedSubject.value === 'all' && subjectCodes.value.length > 1
    ? `${subjectName(task.subject, subjectCatalog.value)}: `
    : ''
  return `${prefix}№${task.task_number}`
}

function percent(value: number, total: number): number {
  return total > 0 ? Math.round((value / total) * 1000) / 10 : 0
}

const taskScoreData = computed<ChartData<'bar'>>(() => ({
  labels: sortedFilteredTasks.value.map(taskLabel),
  datasets: [{
    label: '% от максимума',
    data: sortedFilteredTasks.value.map(task => task.score_ratio_percent),
    backgroundColor: sortedFilteredTasks.value.map((task) => {
      if (task.score_ratio_percent >= 70) {
        return CHART_COLORS.successSoft
      }
      if (task.score_ratio_percent >= 40) {
        return CHART_COLORS.warningSoft
      }
      return CHART_COLORS.errorSoft
    }),
    borderRadius: 4,
    maxBarThickness: 22
  }]
}))

const taskStatusData = computed<ChartData<'bar'>>(() => ({
  labels: sortedFilteredTasksByStatus.value.map(taskLabel),
  datasets: [
    {
      label: 'Верно',
      data: sortedFilteredTasksByStatus.value.map(task =>
        percent(task.correct_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.success,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'Частично',
      data: sortedFilteredTasksByStatus.value.map(task =>
        percent(task.partial_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.warning,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'Неверно',
      data: sortedFilteredTasksByStatus.value.map(task =>
        percent(task.incorrect_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.error,
      stack: 'tasks',
      maxBarThickness: 22
    },
    {
      label: 'На проверке',
      data: sortedFilteredTasksByStatus.value.map(task =>
        percent(task.pending_answers, task.total_answers)
      ),
      backgroundColor: CHART_COLORS.purple,
      stack: 'tasks',
      maxBarThickness: 22
    }
  ]
}))

const taskChartHeight = computed(
  () => Math.max(250, filteredTasks.value.length * 30)
)

const solvedPieData = computed<ChartData<'doughnut'>>(() => {
  const totals = filteredTasks.value.reduce(
    (acc, task) => {
      acc.correct += task.correct_answers
      acc.partial += task.partial_answers
      acc.incorrect += task.incorrect_answers
      acc.pending += task.pending_answers
      return acc
    },
    { correct: 0, partial: 0, incorrect: 0, pending: 0 }
  )
  return {
    labels: ['Верно', 'Частично', 'Неверно', 'На проверке'],
    datasets: [{
      data: [totals.correct, totals.partial, totals.incorrect, totals.pending],
      backgroundColor: [
        CHART_COLORS.success,
        CHART_COLORS.warning,
        CHART_COLORS.error,
        CHART_COLORS.purple
      ],
      borderWidth: 0
    }]
  }
})

const hasSolvedData = computed(
  () => (taskStats.value?.tasks.length ?? 0) > 0
)

/** Есть ли данные хотя бы для одного графика по ученику. */
const hasChartData = computed(
  () => scoredAttempts.value.length > 0 || hasSolvedData.value
)

function toggleCharts() {
  chartsVisible.value = !chartsVisible.value
}

function showCharts() {
  chartsVisible.value = true
}

async function load(silent = false) {
  if (!studentId.value) {
    return
  }
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    const [studentData, tasksData] = await Promise.all([
      analyticsApi.student(studentId.value),
      analyticsApi.studentTasks(studentId.value)
    ])
    student.value = studentData
    taskStats.value = tasksData
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить данные ученика')
    student.value = null
    taskStats.value = null
  } finally {
    loading.value = false
  }
}

async function loadSubjects() {
  try {
    subjectCatalog.value = await subjectsApi.list()
  } catch {
    subjectCatalog.value = []
  }
}

async function openReview(attempt: StudentAnalyticsAttempt) {
  reviewTitle.value = attempt.variant_title
    ? `Разбор: ${attempt.variant_title}`
    : 'Разбор попытки'
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(attempt.attempt_id)
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить попытку',
      description: apiErrorMessage(err),
      color: 'error'
    })
    reviewOpen.value = false
  } finally {
    reviewLoading.value = false
  }
}

onMounted(async () => {
  void loadSubjects()
  await load()
  await loadJournal()
  refreshTimer = setInterval(() => {
    void load(true)
  }, 5 * 60 * 1000)
})

onBeforeUnmount(() => {
  if (refreshTimer) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
})

watch(studentId, async () => {
  selectedSubject.value = 'all'
  await load()
  await loadJournal()
})
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
      <div class="space-y-3">
        <UButton
          label="К аналитике"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          size="xs"
          to="/dashboard/analytics?tab=students"
        />
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            {{ student?.username ?? 'Ученик' }}
          </h1>
        </div>
        <div
          v-if="student?.groups.length"
          class="flex flex-wrap items-center gap-2"
        >
          <UBadge
            v-for="group in student.groups"
            :key="group.id"
            :label="group.name"
            color="neutral"
            variant="subtle"
            icon="i-lucide-users"
          />
        </div>
      </div>

      <div class="flex flex-col gap-3 sm:flex-row sm:items-end">
        <UFormField
          v-if="subjectOptions.length > 2"
          label="Предмет"
          class="w-full sm:w-60"
        >
          <USelectMenu
            v-model="selectedSubject"
            :items="subjectOptions"
            value-key="value"
            icon="i-lucide-book-open"
            class="w-full"
          />
        </UFormField>
        <UButton
          label="Обновить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="soft"
          :loading="loading"
          @click="load()"
        />
        <UButton
          :label="chartsVisible ? 'Свернуть графики' : 'Показать графики'"
          :icon="chartsVisible ? 'i-lucide-chart-no-axes-column' : 'i-lucide-chart-column'"
          color="neutral"
          variant="ghost"
          @click="toggleCharts"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => load() }]"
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

    <template v-else-if="!errorMessage && student">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ filteredAttempts.length }}
          </p>
          <p class="text-sm text-muted">
            Попыток
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ scoredAttempts.length }}
          </p>
          <p class="text-sm text-muted">
            Учитывается в статистике с баллом
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averagePrimaryLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний первичный (учитывается в статистике)
          </p>
        </UCard>
        <UCard>
          <p
            class="text-3xl font-semibold"
            :class="averageTest == null ? 'text-muted' : 'text-primary'"
          >
            {{ averageTestLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний тестовый
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averageDurationLabel }}
          </p>
          <p class="text-sm text-muted">
            Среднее время (завершённые)
          </p>
        </UCard>
      </div>

      <section
        v-if="chartsVisible && hasChartData"
        class="space-y-3"
      >
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <h2 class="text-lg font-semibold text-highlighted">
            Графики
          </h2>
        </div>

        <div class="grid gap-4 lg:grid-cols-2">
          <AnalyticsChartCard
            v-if="scoredAttempts.length"
            title="Баллы по попыткам"
            subtitle="Тестовый балл — на правой оси."
            icon="i-lucide-chart-line"
            class="lg:col-span-2"
          >
            <AnalyticsLineChart
              :data="scoreTimelineData"
              :options="lineChartOptions({ dualAxis: hasTestScores, showLegend: true })"
              :height="280"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="filteredTasks.length"
            title="Баллы по заданиям"
            subtitle="Средний процент от максимума по каждому номеру."
            icon="i-lucide-chart-no-axes-column"
          >
            <template #actions>
              <AnalyticsSortControl
                :model-value="sortOptionValue(studentTaskScoreSort)"
                :options="STUDENT_TASK_SCORE_SORT_OPTIONS"
                aria-label="Сортировка баллов по заданиям"
                @update:model-value="setStudentTaskScoreSort"
              />
            </template>
            <AnalyticsBarChart
              :data="taskScoreData"
              :options="barChartOptions({ horizontal: true, maxY: 100, integerTicks: false, showLegend: false })"
              :height="taskChartHeight"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="filteredTasks.length"
            title="Как решал задания"
            subtitle="Доли верных, частичных, неверных ответов и ответов на проверке."
            icon="i-lucide-chart-bar-big"
          >
            <template #actions>
              <AnalyticsSortControl
                :model-value="sortOptionValue(studentTaskStatusSort)"
                :options="STUDENT_TASK_STATUS_SORT_OPTIONS"
                aria-label="Сортировка статусов ответов по заданиям"
                @update:model-value="setStudentTaskStatusSort"
              />
            </template>
            <AnalyticsBarChart
              :data="taskStatusData"
              :options="barChartOptions({ horizontal: true, stacked: true, maxY: 100, integerTicks: false, showLegend: true })"
              :height="taskChartHeight"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="hasSolvedData"
            title="Итог по ответам"
            subtitle="Суммарно по всем заданиям."
            icon="i-lucide-pie-chart"
          >
            <AnalyticsDoughnutChart
              :data="solvedPieData"
              :options="doughnutChartOptions()"
              :height="270"
            />
          </AnalyticsChartCard>
        </div>
      </section>

      <UAlert
        v-else-if="hasChartData"
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Графики скрыты"
        description="Разверните графики, чтобы увидеть динамику баллов и разбор заданий."
        :actions="[{ label: 'Показать графики', icon: 'i-lucide-chart-column', onClick: showCharts }]"
      />

      <UAlert
        v-else
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Данных для графиков пока нет"
        description="Графики появятся после первой учитываемой в статистике попытки ученика (завершённой или черновика тренажёра)."
      />

      <section class="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 text-slate-900 shadow-sm">
        <div class="flex flex-wrap items-end justify-end gap-3">
          <div class="flex flex-wrap items-end gap-2">
            <UFormField
              label="С"
              class="text-slate-700"
            >
              <UInput
                v-model="journalFrom"
                type="date"
                color="neutral"
                variant="outline"
                class="bg-white"
              />
            </UFormField>
            <UFormField
              label="По"
              class="text-slate-700"
            >
              <UInput
                v-model="journalTo"
                type="date"
                color="neutral"
                variant="outline"
                class="bg-white"
              />
            </UFormField>
            <UButton
              label="Обновить журнал"
              icon="i-lucide-calendar-days"
              color="primary"
              :loading="journalLoading"
              @click="loadJournal"
            />
          </div>
        </div>
        <UAlert
          v-if="journalError"
          color="error"
          :description="journalError"
        />
        <div
          v-if="journal"
          class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4"
        >
          <div class="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p class="text-xs uppercase tracking-wide text-slate-500">
              Средняя оценка за занятия
            </p>
            <p class="mt-1 text-2xl font-semibold text-slate-900">
              {{ formatMetric(journalAvgGrade) }}
            </p>
            <div class="mt-2 flex items-center gap-2 text-xs">
              <UBadge
                :color="deltaColor(journalAvgGrade, previousJournalAvgGrade)"
                variant="subtle"
                :label="deltaLabel(journalAvgGrade, previousJournalAvgGrade)"
              />
              <span class="text-slate-500">к прошлому периоду ({{ formatMetric(previousJournalAvgGrade) }})</span>
            </div>
          </div>
          <div class="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p class="text-xs uppercase tracking-wide text-slate-500">
              Средний первичный балл по вариантам
            </p>
            <p class="mt-1 text-2xl font-semibold text-slate-900">
              {{ formatMetric(journalAvgPrimary) }}
            </p>
            <div class="mt-2 flex items-center gap-2 text-xs">
              <UBadge
                :color="deltaColor(journalAvgPrimary, previousJournalAvgPrimary)"
                variant="subtle"
                :label="deltaLabel(journalAvgPrimary, previousJournalAvgPrimary)"
              />
              <span class="text-slate-500">к прошлому периоду ({{ formatMetric(previousJournalAvgPrimary) }})</span>
            </div>
          </div>
          <div class="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p class="text-xs uppercase tracking-wide text-slate-500">
              Домашние задания в срок
            </p>
            <p class="mt-1 text-2xl font-semibold text-slate-900">
              {{ homeworkOnTimeCount(journal.homework ?? []) }} / {{ journal.homework.length || 0 }}
            </p>
            <p class="mt-2 text-xs text-slate-500">
              за выбранный период
            </p>
          </div>
          <div class="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p class="text-xs uppercase tracking-wide text-slate-500">
              Посещение
            </p>
            <p class="mt-1 text-2xl font-semibold text-slate-900">
              {{ journal.attendance.filter(item => item.attendance === 'present' || item.attendance === 'late').length }} / {{ journal.attendance.length || 0 }}
            </p>
            <p class="mt-2 text-xs text-slate-500">
              был/опоздал от отмеченных занятий
            </p>
          </div>
        </div>
        <UAccordion
          v-if="journal"
          v-model="journalAccordionOpen"
          type="multiple"
          :items="journalAccordionItems"
          :unmount-on-hide="false"
        >
          <template #results-body>
            <div
              v-if="journal.results.length"
              class="space-y-2"
            >
              <div
                v-for="result in journal.results"
                :key="result.attempt_id"
                class="flex items-center justify-between gap-3 text-sm"
              >
                <span class="truncate text-slate-700">{{ result.variant.title || `Вариант #${result.variant.id}` }}</span>
                <UBadge
                  :label="presentJournalResult(result).label"
                  :color="presentJournalResult(result).color"
                  :title="presentJournalResult(result).title"
                  variant="subtle"
                />
              </div>
            </div>
            <p
              v-else
              class="text-sm text-slate-500"
            >
              Нет данных за период.
            </p>
          </template>

          <template #dynamics-body>
            <div
              v-if="dailyDynamics.length"
              class="space-y-3"
            >
              <div class="flex flex-wrap items-center gap-4 text-xs text-slate-600">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-2.5 rounded-sm bg-sky-500" /> Решено заданий
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-2.5 rounded-sm bg-emerald-500" /> Верно
                </span>
              </div>
              <div class="flex h-36 items-end gap-2 border-b border-l border-slate-200 px-2 pb-2">
                <div
                  v-for="(point, index) in dailyDynamics"
                  :key="`${point.date}-${index}`"
                  class="flex min-w-0 flex-1 flex-col items-center justify-end gap-1"
                  :title="`${formatDate(point.date)}: решено заданий — ${point.tasks_solved}, верно — ${point.tasks_correct}`"
                >
                  <div class="flex w-full items-end justify-center gap-1">
                    <div class="flex w-1/2 max-w-4 flex-col items-center gap-0.5">
                      <span class="text-[10px] font-medium text-slate-700">{{ point.tasks_solved }}</span>
                      <div
                        class="w-full rounded-t bg-sky-500"
                        :style="{ height: dailyBarHeight(point.tasks_solved, dailyDynamicsMax) }"
                      />
                    </div>
                    <div class="flex w-1/2 max-w-4 flex-col items-center gap-0.5">
                      <span class="text-[10px] font-medium text-emerald-700">{{ point.tasks_correct }}</span>
                      <div
                        class="w-full rounded-t bg-emerald-500"
                        :style="{ height: dailyBarHeight(point.tasks_correct, dailyDynamicsMax) }"
                      />
                    </div>
                  </div>
                  <span class="w-full truncate text-center text-[10px] text-slate-500">{{ formatDate(point.date) }}</span>
                </div>
              </div>
            </div>
            <p
              v-else
              class="text-sm text-slate-500"
            >
              Нет данных за период.
            </p>
            <div class="mt-3 flex flex-wrap items-center gap-2 text-xs text-slate-600">
              <span>Средний первичный балл по вариантам:</span>
              <span class="font-medium text-slate-900">{{ formatMetric(journalAvgPrimary) }}</span>
              <UBadge
                :color="deltaColor(journalAvgPrimary, previousJournalAvgPrimary)"
                variant="subtle"
                :label="`Δ ${deltaLabel(journalAvgPrimary, previousJournalAvgPrimary)}`"
              />
              <span class="text-slate-500">ранее {{ formatMetric(previousJournalAvgPrimary) }}</span>
            </div>
          </template>

          <template #task_numbers-body>
            <StudentJournalTaskNumbers
              v-if="journal.task_numbers.length"
              :tasks="journal.task_numbers"
            />
            <p
              v-else
              class="text-sm text-slate-500"
            >
              Нет данных за период.
            </p>
          </template>

          <template #task_activity-body>
            <div class="max-h-64 overflow-y-auto text-sm">
              <table class="w-full border-collapse text-left">
                <thead class="text-xs text-slate-500">
                  <tr>
                    <th class="border-b border-slate-200 py-1">
                      Дата
                    </th>
                    <th class="border-b border-slate-200 py-1">
                      №
                    </th>
                    <th class="border-b border-slate-200 py-1">
                      Тип
                    </th>
                    <th class="border-b border-slate-200 py-1">
                      Решено
                    </th>
                    <th class="border-b border-slate-200 py-1">
                      Верно
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="(row, index) in journal.task_activity"
                    :key="`${row.date}-${row.number}-${row.answer_type}-${index}`"
                    class="border-b border-slate-100"
                  >
                    <td class="py-1">
                      {{ formatDate(row.date) }}
                    </td>
                    <td class="py-1">
                      {{ row.number }}
                    </td>
                    <td class="py-1">
                      {{ row.answer_type }}
                    </td>
                    <td class="py-1">
                      {{ row.solved }} / {{ row.total }}
                    </td>
                    <td class="py-1">
                      <UBadge
                        :label="String(row.correct)"
                        size="xs"
                        variant="subtle"
                        :color="row.solved <= 0 ? 'neutral' : row.correct === row.solved ? 'success' : row.correct === 0 ? 'error' : 'warning'"
                        :title="`Верно ${row.correct} из ${row.solved} решённых`"
                      />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>

          <template #homework-body>
            <p class="text-sm text-slate-700">
              Сдано в срок: {{ homeworkOnTimeCount(journal.homework ?? []) }} / {{ journal.homework.length || 0 }}
            </p>
            <div
              v-if="journal.homework.length"
              class="mt-3 space-y-2"
            >
              <div
                v-for="item in journal.homework"
                :key="item.id"
                class="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
              >
                <span class="text-slate-700">
                  {{ formatDateTime(item.occurrence_start) }}
                  <span
                    v-if="item.total_tasks"
                    class="text-xs text-slate-500"
                  >решено {{ item.solved_tasks }}/{{ item.total_tasks }}</span>
                  <span
                    v-if="item.is_draft"
                    class="block text-[11px] text-slate-500"
                  >попытка не завершена</span>
                </span>
                <UBadge
                  :label="homeworkView(item).label"
                  :color="homeworkView(item).color"
                  variant="subtle"
                  :title="homeworkView(item).title"
                />
              </div>
            </div>
          </template>

          <template #lesson_work-body>
            <div class="mb-3 flex items-center justify-end gap-2">
              <span class="text-sm text-slate-500">Шкала {{ scaleMin }}–{{ scaleMax }}</span>
            </div>
            <div class="mb-4 flex flex-wrap items-end gap-2">
              <UFormField label="Мин. шкалы">
                <UInput
                  v-model.number="scaleMin"
                  type="number"
                  min="0"
                  max="100"
                />
              </UFormField>
              <UFormField label="Макс. шкалы">
                <UInput
                  v-model.number="scaleMax"
                  type="number"
                  min="1"
                  max="100"
                />
              </UFormField>
              <UButton
                label="Сохранить шкалу"
                variant="soft"
                @click="saveScale"
              />
            </div>
            <div
              v-if="calendarLessons.length"
              class="space-y-3"
            >
              <div
                v-for="lesson in calendarLessons"
                :key="`${lesson.event_id}-${lesson.occurrence_start}`"
                class="flex flex-wrap items-center gap-2 border-t border-default pt-2"
              >
                <span class="min-w-40 text-sm">{{ formatDateTime(lesson.occurrence_start) }} · {{ lesson.title }}</span>
                <UBadge
                  :label="attendanceLabel(lessonRecord(lesson)?.attendance ?? 'not_marked')"
                  :color="attendanceColor(lessonRecord(lesson)?.attendance ?? 'not_marked')"
                  variant="subtle"
                  size="xs"
                />
                <USelect
                  :model-value="lessonRecord(lesson)?.attendance ?? 'not_marked'"
                  :items="[
                    { value: 'not_marked', label: 'Не отмечен' },
                    { value: 'present', label: 'Был' },
                    { value: 'absent', label: 'Отсутствовал' },
                    { value: 'late', label: 'Опоздал' },
                    { value: 'excused', label: 'Уважительная причина' },
                    { value: 'sick', label: 'Болеет' }
                  ]"
                  value-key="value"
                  class="w-52"
                  @update:model-value="(value) => saveLesson(lesson, String(value), lessonRecord(lesson)?.grade ?? null)"
                />
                <UInput
                  :model-value="lessonRecord(lesson)?.grade == null ? '' : String(lessonRecord(lesson)?.grade)"
                  type="number"
                  :min="scaleMin"
                  :max="scaleMax"
                  placeholder="Оценка"
                  class="w-28"
                  :style="gradeInputStyle(lesson)"
                  @change="(event) => saveLesson(lesson, lessonRecord(lesson)?.attendance ?? 'not_marked', parseGrade((event.target as HTMLInputElement).value))"
                />
                <UBadge
                  v-if="lessonRecord(lesson)?.grade != null"
                  :label="`Оценка ${lessonRecord(lesson)?.grade}`"
                  color="neutral"
                  variant="outline"
                  size="xs"
                  :style="{ borderColor: gradeColor(lessonRecord(lesson)?.grade, scaleMin, scaleMax), color: gradeColor(lessonRecord(lesson)?.grade, scaleMin, scaleMax) }"
                />

                <template v-if="((journal?.lesson_work?.grade_columns ?? journal?.lesson_work?.columns)?.length || 0) > 0">
                  <div
                    v-for="col in (journal?.lesson_work?.grade_columns ?? journal?.lesson_work?.columns ?? []).filter((c) => c.event_id === lesson.event_id && c.occurrence_start === lesson.occurrence_start)"
                    :key="col.id"
                    class="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-xs"
                  >
                    <span class="text-slate-500">{{ col.title }}:</span>
                    <span
                      v-if="col.source_kind === 'manual'"
                      class="font-medium"
                      :style="{ color: gradeColor((journal?.lesson_work?.grade_cells ?? journal?.lesson_work?.cells ?? []).find((c) => c.column_id === col.id)?.value ?? null, col.effective_min_value, col.effective_max_value) }"
                    >{{ (journal?.lesson_work?.grade_cells ?? journal?.lesson_work?.cells ?? []).find((c) => c.column_id === col.id)?.value ?? '—' }}</span>
                    <span
                      v-else
                      class="font-medium"
                    >{{ (() => { const r = (journal?.lesson_work?.assignment_results || []).find((x) => x.column_id === col.id); if (!r || r.status === 'not_started') return '—'; if (r.score == null) return r.status; return r.max_score != null ? (String(r.score) + '/' + String(r.max_score)) : String(r.score) })() }}</span>
                  </div>
                </template>
              </div>
            </div>
            <p
              v-else
              class="text-sm text-muted"
            >
              Календарных занятий за период нет.
            </p>
            <div class="mt-4">
              <UFormField label="Актуальное сообщение родителю">
                <RichTextEditor
                  v-model="messageEditorModel"
                  placeholder="Сообщение будет заменять предыдущее"
                />
              </UFormField>
              <UButton
                class="mt-2"
                label="Сохранить сообщение"
                variant="soft"
                @click="saveMessage"
              />
            </div>
          </template>

          <template #reports-body>
            <div class="grid gap-2 sm:grid-cols-2">
              <label
                v-for="section in journalSections"
                :key="section.key"
                class="flex items-center gap-2 text-sm"
              ><UCheckbox v-model="reportSections[section.key]" />{{ section.label }}</label>
            </div>
            <div class="mt-4 flex flex-wrap items-end gap-2">
              <UFormField label="Действует до (пусто — бессрочно)">
                <UInput
                  v-model="reportExpiry"
                  type="date"
                />
              </UFormField>
              <UButton
                label="Создать ссылку"
                icon="i-lucide-link"
                :loading="reportBusy"
                @click="createReport"
              />
            </div>
            <UAlert
              v-if="reportToken"
              class="mt-4"
              color="success"
              title="Ссылка создана. Токен показывается только сейчас."
            >
              <template #description>
                <div class="flex flex-wrap items-center gap-2">
                  <code class="break-all">{{ `${reportOrigin}/report/${reportToken}` }}</code><UButton
                    label="Копировать"
                    size="xs"
                    variant="soft"
                    @click="copyReportLink"
                  />
                </div>
              </template>
            </UAlert>
            <div
              v-if="reports.length"
              class="mt-4 space-y-2"
            >
              <div
                v-for="report in reports"
                :key="report.id"
                class="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 p-2 text-sm"
              >
                <div class="min-w-0">
                  <p class="text-slate-800">
                    {{ reportStatus(report) }} · создан {{ report.created_at ? formatDateTime(report.created_at) : '—' }} · до {{ report.expires_at ? formatDateTime(report.expires_at) : 'бессрочно' }}
                  </p>
                </div>
                <div class="flex flex-wrap items-center gap-1">
                  <UButton
                    v-if="isReportActive(report)"
                    label="Скопировать новую ссылку"
                    color="primary"
                    variant="ghost"
                    size="xs"
                    @click="copyNewReportLink(report)"
                  />
                  <UButton
                    v-if="!report.revoked_at"
                    label="Отозвать"
                    color="warning"
                    variant="ghost"
                    size="xs"
                    @click="requestRevokeReport(report)"
                  />
                  <UButton
                    label="Удалить"
                    color="error"
                    variant="ghost"
                    size="xs"
                    @click="hideReport(report)"
                  />
                </div>
              </div>
            </div>
          </template>

          <template #attempts-body>
            <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
              <UBadge
                :label="`Показано: ${filteredAttempts.length}`"
                color="neutral"
                variant="subtle"
                icon="i-lucide-history"
              />
              <AnalyticsSortControl
                :model-value="sortOptionValue(studentAttemptsSort)"
                :options="STUDENT_ATTEMPTS_SORT_OPTIONS"
                aria-label="Сортировка истории попыток по дате"
                @update:model-value="setStudentAttemptsSort"
              />
            </div>

            <div
              v-if="!filteredAttempts.length"
              class="py-10 text-center"
            >
              <UIcon
                name="i-lucide-history"
                class="size-10 text-muted mx-auto mb-3"
              />
              <p class="font-medium text-highlighted">
                Попыток нет
              </p>
              <p class="text-sm text-muted mt-1">
                {{ selectedSubject === 'all'
                  ? 'Ученик ещё не приступал к вариантам.'
                  : 'По выбранному предмету попыток нет.' }}
              </p>
            </div>

            <div
              v-else
              class="overflow-x-auto"
            >
              <table class="w-full border-separate border-spacing-0 text-sm">
                <thead>
                  <tr>
                    <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                      Дата
                    </th>
                    <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                      Вариант
                    </th>
                    <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                      Предмет
                    </th>
                    <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                      Режим / статус
                    </th>
                    <th
                      class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap"
                      title="Длительность только для физически завершённых попыток"
                    >
                      Время
                    </th>
                    <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                      Балл
                    </th>
                    <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                      Тестовый
                    </th>
                    <th class="px-3 py-2" />
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="attempt in sortedFilteredAttempts"
                    :key="attempt.attempt_id"
                    class="border-t border-default"
                  >
                    <td class="px-3 py-2 text-muted whitespace-nowrap">
                      {{ formatDateTime(attempt.finished_at ?? attempt.started_at) }}
                    </td>
                    <td class="px-3 py-2 text-highlighted">
                      {{ attempt.variant_title ?? `Вариант #${attempt.test_template_id}` }}
                    </td>
                    <td class="px-3 py-2 text-muted whitespace-nowrap">
                      {{ attempt.subject ? subjectName(attempt.subject, subjectCatalog) : '—' }}
                    </td>
                    <td class="px-3 py-2 whitespace-nowrap">
                      <span class="block text-xs text-muted">{{ assignmentModeLabel(attempt.mode) }}</span>
                      <UBadge
                        :label="attemptStatusLabel(attempt)"
                        :color="attemptStatusColor(attempt)"
                        variant="subtle"
                        class="mt-1"
                        :title="attemptStatusTitle(attempt)"
                      />
                    </td>
                    <td
                      class="px-3 py-2 text-right text-muted whitespace-nowrap"
                      :title="attemptDurationTitle(attempt)"
                    >
                      {{ attemptDuration(attempt) }}
                    </td>
                    <td class="px-3 py-2 text-right font-mono text-toned whitespace-nowrap">
                      {{ attempt.score ?? '—' }}<span
                        v-if="attempt.max_score != null"
                        class="text-muted"
                      >/{{ attempt.max_score }}</span>
                    </td>
                    <td
                      class="px-3 py-2 text-right font-mono whitespace-nowrap"
                      :class="attempt.test_score == null ? 'text-muted' : 'text-toned'"
                    >
                      {{ attempt.test_score ?? '—' }}
                    </td>
                    <td class="px-3 py-2 text-right">
                      <UButton
                        label="Разбор"
                        icon="i-lucide-search"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        :disabled="!attempt.finished_at"
                        @click="openReview(attempt)"
                      />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </UAccordion>
      </section>

      <TutorStudentBlock
        :student-id="studentId"
        :student-name="student?.username ?? null"
      />
    </template>

    <UModal
      v-model:open="revokeConfirmOpen"
      title="Отозвать ссылку? Родитель больше не сможет открыть этот отчёт."
    >
      <template #footer>
        <div class="flex flex-wrap items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="outline"
            @click="revokeConfirmOpen = false"
          />
          <UButton
            label="Отозвать"
            color="error"
            @click="confirmRevokeReport"
          />
        </div>
      </template>
    </UModal>

    <UModal
      v-model:open="reviewOpen"
      :title="reviewTitle"
      :ui="{ content: 'max-w-3xl max-h-[90vh] overflow-y-auto' }"
    >
      <template #body>
        <div
          v-if="reviewLoading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <AttemptReview
          v-else-if="review"
          :detail="review"
          show-full-simulation
        />
        <p
          v-else
          class="py-8 text-center text-sm text-muted"
        >
          Не удалось загрузить попытку.
        </p>
      </template>
    </UModal>
  </div>
</template>
