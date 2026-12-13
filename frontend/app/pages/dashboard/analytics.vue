<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  AnalyticsStudentRow,
  AnalyticsStudentsResponse,
  AnalyticsSubmission,
  AnswerStatus,
  AssignmentResponse,
  AttemptDetail,
  CriteriaAnalytics,
  CriteriaReasons,
  GroupResponse,
  StudentCriteriaAnalytics,
  Subject,
  VariantAnalytics
} from '~/types/api'
import type { SubjectColorKey } from '~/utils/subjectColors'

import { SUBJECT_COLOR_KEYS, SUBJECT_COLOR_STYLES } from '~/utils/subjectColors'
import {
  CHART_COLORS,
  barChartOptions,
  doughnutChartOptions,
  formatMinutes,
  histogram,
  lineChartOptions,
  scatterChartOptions
} from '~/utils/charts'
import { parseUtc } from '~/utils/datetime'

definePageMeta({ title: 'Аналитика', roles: ['teacher', 'admin'] })

const assignmentsApi = useAssignmentsApi()
const analyticsApi = useAnalyticsApi()
const attemptsApi = useAttemptsApi()
const groupsApi = useGroupsApi()
const subjectsApi = useSubjectsApi()
const route = useRoute()
const toast = useToast()

// Цвета предметов: дефолты (информатика — синий, обществознание — зелёный,
// история — amber) + переопределения пользователя из localStorage.
const { colorKey, colorStyle, setColor, resetAll, hasOverrides } = useSubjectColors()

/** Текущий цвет предмета в редакторе палитры. */
const colorKeyFor = colorKey

/** Класс кружка для сырого ключа цвета (предпросмотр в палитре). */
function colorStyleOverride(key: SubjectColorKey): string {
  return SUBJECT_COLOR_STYLES[key].dot
}

const assignments = ref<AssignmentResponse[]>([])
const subjectCatalog = ref<Subject[]>([])
const variantId = ref<string | undefined>(undefined)
const groupId = ref('0')
const analytics = ref<VariantAnalytics | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')
// Счётчик запросов: ответы устаревших запросов игнорируются (гонка при смене фильтров).
let analyticsRequest = 0

// Назначение, из которого пришли (кнопка «Аналитика» на странице назначений):
// показываем только его учеников, а не весь вариант.
const focusedAssignmentId = ref<number | null>(null)

const focusedAssignment = computed(() =>
  focusedAssignmentId.value != null
    ? assignments.value.find(item => item.id === focusedAssignmentId.value) ?? null
    : null
)

// Варианты, по которым есть назначения: название + предмет (для цвета),
// отсортированы по предмету, затем по названию.
const variantItems = computed(() => {
  const seen = new Map<string, { value: string, label: string, subject: string | null }>()
  for (const assignment of assignments.value) {
    const key = String(assignment.test_template_id)
    if (!seen.has(key)) {
      seen.set(key, {
        value: key,
        label: assignment.variant_title ?? `Вариант #${assignment.test_template_id}`,
        subject: assignment.subject ?? null
      })
    }
  }
  return [...seen.values()].sort(
    (a, b) =>
      subjectName(a.subject ?? '', subjectCatalog.value).localeCompare(
        subjectName(b.subject ?? '', subjectCatalog.value)
      ) || a.label.localeCompare(b.label)
  )
})

/** Цветной кружок предмета варианта (в списке и в триггере селекта). */
function variantDotClass(item: { subject: string | null } | undefined): string {
  return colorStyle(item?.subject ?? null).dot
}

/** Выбранный вариант — для кружка в триггере селекта. */
const selectedVariantItem = computed(() =>
  variantItems.value.find(item => item.value === variantId.value)
)

/** Подпись предмета для списка вариантов. */
function variantSubjectLabel(item: { subject: string | null } | undefined): string {
  return item?.subject ? subjectName(item.subject, subjectCatalog.value) : ''
}

/** Цветные кружки для сгруппированного списка групп не нужны — группы однотипны. */

// Группы, которым назначен выбранный вариант (первый пункт — «все группы»).
const groupItems = computed(() => {
  const seen = new Map<string, string>()
  const vid = variantId.value
  for (const assignment of assignments.value) {
    const at = String(assignment.test_template_id)
    if (vid != null && vid !== '' && at !== vid) {
      continue
    }
    if (assignment.group_id != null) {
      const gkey = String(assignment.group_id)
      if (!seen.has(gkey)) {
        seen.set(gkey, assignment.group_name ?? `Группа #${assignment.group_id}`)
      }
    }
  }
  const groups = [...seen.entries()]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label))
  return [{ value: '0', label: 'Все группы' }, ...groups]
})

// Колонка «Группа» нужна, только когда показано несколько групп сразу.
const showGroupColumn = computed(
  () => focusedAssignmentId.value == null && groupId.value === '0' && groupItems.value.length > 2
)

async function loadAnalytics(silent = false) {
  if (variantId.value == null || variantId.value === '') {
    analytics.value = null
    return
  }
  const requestId = ++analyticsRequest
  if (!silent) {
    loading.value = true
  }
  errorMessage.value = ''
  try {
    const selectedGroup = groupId.value === '0' ? undefined : Number(groupId.value)
    const result = await analyticsApi.variant(Number(variantId.value), selectedGroup)
    if (requestId === analyticsRequest) {
      analytics.value = result
    }
  } catch (err) {
    // Не перетираем актуальный срез ответом устаревшего запроса.
    if (requestId === analyticsRequest) {
      errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить аналитику')
      analytics.value = null
    }
  } finally {
    if (requestId === analyticsRequest) {
      loading.value = false
    }
  }
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    // Справочник нужен для подписей/цветов предметов; его падение не должно
    // ломать экран — ловим отдельно.
    try {
      subjectCatalog.value = await subjectsApi.list()
    } catch {
      subjectCatalog.value = []
    }
    assignments.value = await assignmentsApi.list()

    // Фокус на конкретном назначении (переход со страницы «Назначения»).
    const queryAssignment = Number(route.query.assignment)
    if (Number.isFinite(queryAssignment) && queryAssignment > 0) {
      const target = assignments.value.find(item => item.id === queryAssignment)
      if (target) {
        focusedAssignmentId.value = target.id
        variantId.value = String(target.test_template_id)
        groupId.value = target.group_id != null ? String(target.group_id) : '0'
      }
    }

    if (variantId.value == null || variantId.value === '') {
      const queryVariant = Number(route.query.variant)
      variantId.value = Number.isFinite(queryVariant) && queryVariant > 0
        ? String(queryVariant)
        : variantItems.value[0]?.value
    }
    if (groupId.value === '0') {
      const queryGroup = Number(route.query.group)
      if (Number.isFinite(queryGroup) && queryGroup > 0) {
        groupId.value = String(queryGroup)
      }
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить назначения')
    loading.value = false
    return
  }
  // Аналитика подтянется по watch на variantId/groupId (refs только что изменились).
}

onMounted(load)
onMounted(loadGroups)

// Во время контрольной автоматически обновляем активные попытки раз в 5 минут.
let analyticsRefreshTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  analyticsRefreshTimer = setInterval(() => {
    if (activeTab.value === 'variant' && variantId.value) {
      void loadAnalytics(true)
    } else if (activeTab.value === 'students') {
      void loadStudents(true)
    }
  }, 5 * 60 * 1000)
})
onBeforeUnmount(() => {
  if (analyticsRefreshTimer) {
    clearInterval(analyticsRefreshTimer)
    analyticsRefreshTimer = null
  }
})

function refreshCurrentAnalytics() {
  if (activeTab.value === 'variant') {
    void loadAnalytics()
  } else {
    void loadStudents()
  }
}

function toggleCharts() {
  chartsVisible.value = !chartsVisible.value
}

function showCharts() {
  chartsVisible.value = true
}

// Один watch на оба параметра: смена варианта и группы не порождает два запроса.
watch([variantId, groupId], () => {
  // Сбрасываем группу, если она не относится к выбранному варианту.
  if (!groupItems.value.some(item => item.value === groupId.value)) {
    groupId.value = '0'
    return
  }
  // Новый срез — старый поиск может скрыть всех учеников, сбрасываем его.
  search.value = ''
  loadAnalytics()
})

// Срез по выбранному варианту/группе; при фокусе на назначении — только его ученики.
const scopedSubmissions = computed(() => {
  const list = analytics.value?.submissions ?? []
  if (focusedAssignmentId.value == null) {
    return list
  }
  return list.filter(item => item.assignment_id === focusedAssignmentId.value)
})

// Считаем уникальных учеников: в срез может попасть один ученик из нескольких групп.
const assignedCount = computed(
  () => new Set(scopedSubmissions.value.map(item => item.student_id)).size
)

// Графики считаем по людям, а не по строкам назначений: если ученик попал в
// срез из нескольких групп, оставляем его последнюю попытку.
const chartSubmissions = computed(() => {
  const byStudent = new Map<string, AnalyticsSubmission>()
  for (const submission of scopedSubmissions.value) {
    const previous = byStudent.get(submission.student_id)
    if (!previous) {
      byStudent.set(submission.student_id, submission)
      continue
    }
    const previousTime = previous.finished_at ?? previous.started_at ?? ''
    const nextTime = submission.finished_at ?? submission.started_at ?? ''
    if (nextTime >= previousTime) {
      byStudent.set(submission.student_id, submission)
    }
  }
  return [...byStudent.values()]
})

const chartFinished = computed(
  () => chartSubmissions.value.filter(item => item.is_finished)
)

const averageScore = computed(() => {
  const scored = chartFinished.value
    .map(item => item.score)
    .filter((value): value is number => value != null)
  if (!scored.length) {
    return null
  }
  return scored.reduce((sum, value) => sum + value, 0) / scored.length
})

/** Средний балл с русским разделителем дробной части (4,5). */
const averageScoreLabel = computed(() =>
  averageScore.value == null
    ? '—'
    : averageScore.value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
)

/** Есть ли у среза тестовые баллы (настроена шкала перевода). */
const hasTestScores = computed(
  () => chartFinished.value.some(item => item.test_score != null)
)

const averageTestScore = computed(() => {
  const scored = chartFinished.value
    .map(item => item.test_score)
    .filter((value): value is number => value != null)
  if (!scored.length) {
    return null
  }
  return scored.reduce((sum, value) => sum + value, 0) / scored.length
})

const averageTestScoreLabel = computed(() =>
  averageTestScore.value == null
    ? '—'
    : averageTestScore.value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
)

// --- Данные графиков по варианту/группе ---

/** Распределение первичных баллов: балл → сколько учеников. */
const primaryDistribution = computed(() =>
  histogram(
    chartFinished.value
      .map(item => item.score)
      .filter((value): value is number => value != null),
    1,
    analytics.value?.max_score
  )
)

const primaryDistributionData = computed<ChartData<'bar'>>(() => ({
  labels: primaryDistribution.value.labels,
  datasets: [{
    label: 'Учеников',
    data: primaryDistribution.value.counts,
    backgroundColor: CHART_COLORS.primarySoft,
    borderColor: CHART_COLORS.primary,
    borderWidth: 1,
    borderRadius: 4,
    maxBarThickness: 30
  }]
}))

/** Распределение тестовых баллов: шаг 5, чтобы 100 баллов читались. */
const testDistribution = computed(() => {
  const values = chartFinished.value
    .map(item => item.test_score)
    .filter((value): value is number => value != null)
  const max = values.length ? Math.max(100, ...values) : 100
  return histogram(values, 5, max)
})

const testDistributionData = computed<ChartData<'bar'>>(() => ({
  labels: testDistribution.value.labels,
  datasets: [{
    label: 'Учеников',
    data: testDistribution.value.counts,
    backgroundColor: CHART_COLORS.purpleSoft,
    borderColor: CHART_COLORS.purple,
    borderWidth: 1,
    borderRadius: 4,
    maxBarThickness: 30
  }]
}))

interface TaskChartStat {
  order: number
  number: number
  maxPoints: number
  students: number
  correct: number
  partial: number
  incorrect: number
  pending: number
  none: number
  points: number
  /** Набранные баллы в процентах от максимума по всем ученикам. */
  scorePercent: number
}

/** Статусы и баллы по каждой позиции варианта (последние попытки учеников). */
const taskChartStats = computed<TaskChartStat[]>(() => {
  const tasks = analytics.value?.tasks ?? []
  const rows = chartSubmissions.value
  return tasks.map((task) => {
    let correct = 0
    let partial = 0
    let incorrect = 0
    let pending = 0
    let none = 0
    let points = 0
    for (const row of rows) {
      const status = row.statuses[String(task.order)]
      if (status === 'correct') {
        correct += 1
      } else if (status === 'partial') {
        partial += 1
      } else if (status === 'incorrect') {
        incorrect += 1
      } else if (status === 'на_проверке') {
        pending += 1
      } else {
        none += 1
      }
      const value = row.points?.[String(task.order)]
      if (value != null) {
        points += value
      }
    }
    const students = rows.length
    const maxTotal = students * task.max_points
    return {
      order: task.order,
      number: task.number,
      maxPoints: task.max_points,
      students,
      correct,
      partial,
      incorrect,
      pending,
      none,
      points,
      scorePercent: maxTotal > 0 ? (points / maxTotal) * 100 : 0
    }
  })
})

/** 100%-ная диаграмма выполнения: доли статусов по каждому заданию. */
const taskCompletionData = computed<ChartData<'bar'>>(() => {
  const stats = taskChartStats.value
  const toPercent = (value: number, total: number) =>
    total > 0 ? Math.round((value / total) * 1000) / 10 : 0
  return {
    labels: stats.map(item => String(item.order)),
    datasets: [
      {
        label: 'Верно',
        data: stats.map(item => toPercent(item.correct, item.students)),
        backgroundColor: CHART_COLORS.success,
        stack: 'tasks',
        maxBarThickness: 28
      },
      {
        label: 'Частично',
        data: stats.map(item => toPercent(item.partial, item.students)),
        backgroundColor: CHART_COLORS.warning,
        stack: 'tasks',
        maxBarThickness: 28
      },
      {
        label: 'Неверно',
        data: stats.map(item => toPercent(item.incorrect, item.students)),
        backgroundColor: CHART_COLORS.error,
        stack: 'tasks',
        maxBarThickness: 28
      },
      {
        label: 'На проверке',
        data: stats.map(item => toPercent(item.pending, item.students)),
        backgroundColor: CHART_COLORS.purple,
        stack: 'tasks',
        maxBarThickness: 28
      },
      {
        label: 'Нет ответа',
        data: stats.map(item => toPercent(item.none, item.students)),
        backgroundColor: CHART_COLORS.mutedSoft,
        stack: 'tasks',
        maxBarThickness: 28
      }
    ]
  }
})

/** Средний процент от максимума по каждому заданию. */
const taskScoreData = computed<ChartData<'bar'>>(() => ({
  labels: taskChartStats.value.map(item => String(item.order)),
  datasets: [{
    label: '% от максимума',
    data: taskChartStats.value.map(item => Math.round(item.scorePercent * 10) / 10),
    backgroundColor: taskChartStats.value.map((item) => {
      if (item.scorePercent >= 70) {
        return CHART_COLORS.successSoft
      }
      if (item.scorePercent >= 40) {
        return CHART_COLORS.warningSoft
      }
      return CHART_COLORS.errorSoft
    }),
    borderRadius: 4,
    maxBarThickness: 28
  }]
}))

/** Круговая диаграмма: верно / частично / неверно / нет ответа. */
const solvedPieData = computed<ChartData<'doughnut'>>(() => {
  const totals = { correct: 0, partial: 0, incorrect: 0, pending: 0, none: 0 }
  for (const item of taskChartStats.value) {
    totals.correct += item.correct
    totals.partial += item.partial
    totals.incorrect += item.incorrect
    totals.pending += item.pending
    totals.none += item.none
  }
  return {
    labels: ['Верно', 'Частично', 'Неверно', 'На проверке', 'Нет ответа'],
    datasets: [{
      data: [totals.correct, totals.partial, totals.incorrect, totals.pending, totals.none],
      backgroundColor: [
        CHART_COLORS.success,
        CHART_COLORS.warning,
        CHART_COLORS.error,
        CHART_COLORS.purple,
        CHART_COLORS.mutedSoft
      ],
      borderWidth: 0
    }]
  }
})

/** Дневная динамика: средний первичный и тестовый балл сдач. */
const timelinePoints = computed(() => {
  const buckets = new Map<string, {
    key: string
    label: string
    count: number
    scoreSum: number
    scoreCount: number
    testSum: number
    testCount: number
  }>()
  for (const row of chartFinished.value) {
    const date = parseUtc(row.finished_at)
    if (!date) {
      continue
    }
    const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
    const entry = buckets.get(key) ?? {
      key,
      label: date.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' }),
      count: 0,
      scoreSum: 0,
      scoreCount: 0,
      testSum: 0,
      testCount: 0
    }
    entry.count += 1
    if (row.score != null) {
      entry.scoreSum += row.score
      entry.scoreCount += 1
    }
    if (row.test_score != null) {
      entry.testSum += row.test_score
      entry.testCount += 1
    }
    buckets.set(key, entry)
  }
  return [...buckets.values()].sort((a, b) => a.key.localeCompare(b.key))
})

const timelineData = computed<ChartData<'line'>>(() => {
  const datasets: ChartData<'line'>['datasets'] = [{
    label: 'Средний первичный',
    data: timelinePoints.value.map(item =>
      item.scoreCount ? Math.round((item.scoreSum / item.scoreCount) * 10) / 10 : null
    ),
    borderColor: CHART_COLORS.primary,
    backgroundColor: CHART_COLORS.primary,
    tension: 0.3,
    spanGaps: true,
    yAxisID: 'y'
  }]
  if (hasTestScores.value) {
    datasets.push({
      label: 'Средний тестовый',
      data: timelinePoints.value.map(item =>
        item.testCount ? Math.round((item.testSum / item.testCount) * 10) / 10 : null
      ),
      borderColor: CHART_COLORS.purple,
      backgroundColor: CHART_COLORS.purple,
      tension: 0.3,
      spanGaps: true,
      yAxisID: 'y1'
    })
  }
  return {
    labels: timelinePoints.value.map(item => item.label),
    datasets
  }
})

/** Распределение времени решения по корзинам. */
const TIME_BUCKETS = [
  { label: '< 30 мин', limit: 30 },
  { label: '30–59 мин', limit: 60 },
  { label: '60–89 мин', limit: 90 },
  { label: '90–119 мин', limit: 120 },
  { label: '120–179 мин', limit: 180 },
  { label: '180 мин и больше', limit: Number.POSITIVE_INFINITY }
]

const timeSpentBuckets = computed(() => {
  const counts = TIME_BUCKETS.map(() => 0)
  for (const row of chartFinished.value) {
    const minutes = row.execution_time_minutes
    if (minutes == null) {
      continue
    }
    const index = TIME_BUCKETS.findIndex(bucket => minutes < bucket.limit)
    const target = index === -1 ? counts.length - 1 : index
    counts[target] = (counts[target] ?? 0) + 1
  }
  return counts
})

const timeSpentData = computed<ChartData<'bar'>>(() => ({
  labels: TIME_BUCKETS.map(bucket => bucket.label),
  datasets: [{
    label: 'Учеников',
    data: timeSpentBuckets.value,
    backgroundColor: CHART_COLORS.tealSoft,
    borderColor: CHART_COLORS.teal,
    borderWidth: 1,
    borderRadius: 4,
    maxBarThickness: 42
  }]
}))

/** Точки «время решения × первичный балл». */
const scatterPoints = computed(() =>
  chartFinished.value
    .filter(row => row.score != null && row.execution_time_minutes != null)
    .map(row => ({
      x: row.execution_time_minutes as number,
      y: row.score as number
    }))
)

const timeScoreData = computed<ChartData<'scatter'>>(() => ({
  datasets: [{
    label: 'Ученики',
    data: scatterPoints.value,
    backgroundColor: CHART_COLORS.primarySoft,
    borderColor: CHART_COLORS.primary,
    pointRadius: 5,
    pointHoverRadius: 7
  }]
}))

const displayedSubmissions = computed(() => {
  let list = [...scopedSubmissions.value]
  const term = search.value.trim().toLowerCase()
  if (term) {
    list = list.filter(item => item.username.toLowerCase().includes(term))
  }
  return list
})

function statusColor(status: AnswerStatus | undefined): string {
  if (status === 'correct') {
    return 'bg-success'
  }
  if (status === 'partial') {
    return 'bg-warning'
  }
  if (status === 'incorrect') {
    return 'bg-error'
  }
  return 'bg-elevated border border-default'
}

function statusTitle(order: number, submission: AnalyticsSubmission): string {
  const savedAnswer = submission.answers?.[String(order)]?.trim()
  const task = analytics.value?.tasks.find(item => item.order === order)
  const correctAnswer = task?.correct_answer?.trim()
  const status = submission.statuses[String(order)]
  const label = status === 'correct'
    ? 'Верно'
    : status === 'partial'
      ? 'Частично верно'
      : status === 'incorrect'
        ? 'Неверно'
        : status === 'на_проверке'
          ? 'На проверке'
          : 'Нет оценки'
  const points = submission.points?.[String(order)]
  const maxPoints = task?.max_points
  const score = points != null && maxPoints != null ? ` · ${points}/${maxPoints} б.` : ''
  const answerPart = savedAnswer
    ? `Ответ ученика: ${savedAnswer}`
    : (!submission.is_finished && submission.mode !== 'trainer'
        ? 'Ответ ещё не сохранён'
        : 'Ответ ученика: —')
  const correctPart = correctAnswer ? `Правильный ответ: ${correctAnswer}` : ''
  return [
    `Задание ${order}: ${label}${score}`,
    answerPart,
    correctPart
  ].filter(Boolean).join(' · ')
}

function statusLabel(status: AnswerStatus | undefined): string {
  if (status === 'correct') return 'Верно'
  if (status === 'partial') return 'Частично верно'
  if (status === 'incorrect') return 'Неверно'
  if (status === 'на_проверке') return 'На проверке'
  return ''
}

function statusTextColor(status: AnswerStatus | undefined): string {
  if (status === 'correct') return 'text-success'
  if (status === 'partial' || status === 'на_проверке') return 'text-warning'
  if (status === 'incorrect') return 'text-error'
  return 'text-muted'
}

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewStudent = ref<string | null>(null)

// Карточка успеваемости ученика (ТЗ, раздел 12).
const studentCardOpen = ref(false)
const studentCardId = ref<string | null>(null)
const studentCardName = ref<string | null>(null)

function openStudentCard(submission: AnalyticsSubmission) {
  studentCardId.value = submission.student_id
  studentCardName.value = submission.username
  studentCardOpen.value = true
}

/**
 * Прямой переход к ручной проверке работы ученика.
 *
 * Очередь фильтруется по ученику и варианту, поэтому учителю не нужно
 * заново искать работу в общем списке. `review_state=active` оставляет
 * только ответы, которые ещё ждут проверки.
 */
function reviewQueueLink(submission: AnalyticsSubmission) {
  const query: Record<string, string> = {
    student_id: submission.student_id,
    review_state: 'active'
  }
  if (analytics.value?.test_template_id != null) {
    query.test_template_id = String(analytics.value.test_template_id)
  }
  return { path: '/dashboard/reviews', query }
}

async function openReview(submission: AnalyticsSubmission) {
  if (!submission.attempt_id) {
    return
  }
  reviewStudent.value = submission.username
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(submission.attempt_id)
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

// --- Аналитика по критериям Части 2 (ТЗ, раздел 12) ---
const criteria = ref<CriteriaAnalytics | null>(null)
const criteriaReasons = ref<CriteriaReasons | null>(null)
const criteriaLoading = ref(false)
// Счётчик запросов: ответы устаревших срезов игнорируются.
let criteriaRequest = 0

const criteriaStats = computed(() => criteria.value?.criteria ?? [])
const criteriaReasonsList = computed(() => criteriaReasons.value?.reasons ?? [])
// Критерии считаются по предмету варианта; показываем блок, только если есть проверенные работы.
const hasCriteriaData = computed(
  () => (criteria.value?.reviews_count ?? 0) > 0 || criteriaReasonsList.value.length > 0
)

async function loadCriteria() {
  const source = analytics.value
  if (!source) {
    criteria.value = null
    criteriaReasons.value = null
    return
  }
  const current = ++criteriaRequest
  criteriaLoading.value = true
  try {
    const scope = {
      testTemplateId: source.test_template_id,
      groupId: groupId.value === '0' ? undefined : Number(groupId.value)
    }
    const [stats, reasons] = await Promise.all([
      analyticsApi.criteria(source.subject, scope),
      analyticsApi.criteriaReasons(source.subject, scope)
    ])
    if (current === criteriaRequest) {
      criteria.value = stats
      criteriaReasons.value = reasons
    }
  } catch {
    if (current === criteriaRequest) {
      criteria.value = null
      criteriaReasons.value = null
    }
  } finally {
    if (current === criteriaRequest) {
      criteriaLoading.value = false
    }
  }
}

// Новый срез аналитики — перечитываем критерии по тому же фильтру.
watch(analytics, loadCriteria)

const studentCriteriaOpen = ref(false)
const studentCriteriaLoading = ref(false)
const studentCriteriaStudent = ref('')
const studentCriteria = ref<StudentCriteriaAnalytics | null>(null)

async function openStudentCriteria(submission: AnalyticsSubmission) {
  studentCriteriaStudent.value = submission.username
  studentCriteria.value = null
  studentCriteriaOpen.value = true
  studentCriteriaLoading.value = true
  try {
    studentCriteria.value = await analyticsApi.studentCriteria(
      submission.student_id,
      analytics.value?.subject
    )
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить динамику по критериям',
      description: apiErrorMessage(err),
      color: 'error'
    })
    studentCriteriaOpen.value = false
  } finally {
    studentCriteriaLoading.value = false
  }
}

// --- Вкладка «Ученики»: сводка по своим ученикам ---
const activeTab = ref<'variant' | 'students'>('variant')
const chartsVisible = ref(false)
const groups = ref<GroupResponse[]>([])
const studentGroupId = ref('0')
const studentSubject = ref('all')
const studentsSearch = ref('')
const studentsData = ref<AnalyticsStudentsResponse | null>(null)
const studentsLoading = ref(false)
const studentsError = ref('')
let studentsRequest = 0

const studentGroupItems = computed(() => [
  { value: '0', label: 'Все группы' },
  ...groups.value.map(group => ({ value: String(group.id), label: group.name }))
])

const studentSubjectItems = computed(() => [
  { value: 'all', label: 'Все предметы' },
  ...subjectCatalog.value.map(subject => ({ value: subject.code, label: subject.name }))
])

const filteredStudents = computed<AnalyticsStudentRow[]>(() => {
  const rows = studentsData.value?.students ?? []
  const term = studentsSearch.value.trim().toLowerCase()
  return term ? rows.filter(row => row.username.toLowerCase().includes(term)) : rows
})

const studentsWithAttempts = computed(
  () => (studentsData.value?.students ?? []).filter(row => row.attempts_count > 0)
)

/** Есть ли по вкладке «Ученики» данные хотя бы для одного графика. */
const hasStudentsCharts = computed(
  () => (studentsData.value?.students.length ?? 0) > 0
)

const studentsAverageScore = computed(() => {
  const values = studentsWithAttempts.value
    .map(row => row.average_score)
    .filter((value): value is number => value != null)
  if (!values.length) {
    return null
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length
})

const studentsAverageScoreLabel = computed(() =>
  studentsAverageScore.value == null
    ? '—'
    : studentsAverageScore.value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
)

const studentsAverageTestScore = computed(() => {
  const values = studentsWithAttempts.value
    .map(row => row.average_test_score)
    .filter((value): value is number => value != null)
  if (!values.length) {
    return null
  }
  return values.reduce((sum, value) => sum + value, 0) / values.length
})

const studentsAverageTestLabel = computed(() =>
  studentsAverageTestScore.value == null
    ? '—'
    : studentsAverageTestScore.value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
)

/** Топ учеников по среднему первичному баллу (для горизонтальной диаграммы). */
const topStudents = computed(() =>
  [...studentsWithAttempts.value]
    .filter(row => row.average_score != null)
    .sort((a, b) => (b.average_score ?? 0) - (a.average_score ?? 0))
    .slice(0, 12)
)

const topStudentsData = computed<ChartData<'bar'>>(() => ({
  labels: topStudents.value.map(row => row.username),
  datasets: [{
    label: 'Средний первичный балл',
    data: topStudents.value.map(row => row.average_score ?? 0),
    backgroundColor: CHART_COLORS.primarySoft,
    borderColor: CHART_COLORS.primary,
    borderWidth: 1,
    borderRadius: 4,
    maxBarThickness: 24
  }]
}))

const topStudentsChartHeight = computed(
  () => Math.max(260, topStudents.value.length * 28)
)

/** Сколько учеников уже приступали к вариантам, а сколько ещё нет. */
const studentsActivityData = computed<ChartData<'doughnut'>>(() => {
  const total = studentsData.value?.students.length ?? 0
  const active = studentsWithAttempts.value.length
  return {
    labels: ['Есть попытки', 'Нет попыток'],
    datasets: [{
      data: [active, Math.max(0, total - active)],
      backgroundColor: [CHART_COLORS.success, CHART_COLORS.mutedSoft],
      borderWidth: 0
    }]
  }
})

async function loadGroups() {
  try {
    groups.value = await groupsApi.list()
  } catch {
    groups.value = []
  }
}

async function loadStudents(silent = false) {
  const requestId = ++studentsRequest
  if (!silent) {
    studentsLoading.value = true
  }
  studentsError.value = ''
  try {
    const result = await analyticsApi.students({
      groupId: studentGroupId.value === '0' ? undefined : Number(studentGroupId.value),
      subject: studentSubject.value === 'all' ? undefined : studentSubject.value
    })
    if (requestId === studentsRequest) {
      studentsData.value = result
    }
  } catch (err) {
    if (requestId === studentsRequest) {
      studentsError.value = apiErrorMessage(err, 'Не удалось загрузить сводку по ученикам')
      studentsData.value = null
    }
  } finally {
    if (requestId === studentsRequest) {
      studentsLoading.value = false
    }
  }
}

watch(activeTab, (tab) => {
  if (tab === 'students' && studentsData.value == null && !studentsLoading.value) {
    void loadStudents()
  }
})

watch([studentGroupId, studentSubject], () => {
  if (activeTab.value === 'students') {
    void loadStudents()
  }
})

onMounted(() => {
  if (route.query.tab === 'students') {
    activeTab.value = 'students'
  }
})
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div class="space-y-3">
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            Аналитика
          </h1>
          <p class="text-sm text-muted">
            {{ activeTab === 'variant'
              ? 'Последняя попытка каждого ученика по варианту, графики и группировка по группам.'
              : 'Сводка по ученикам: средние баллы, активность и переход к разбору решений.' }}
          </p>
        </div>
        <div class="inline-flex rounded-lg border border-default p-1">
          <UButton
            label="По варианту"
            icon="i-lucide-file-text"
            size="sm"
            :color="activeTab === 'variant' ? 'primary' : 'neutral'"
            :variant="activeTab === 'variant' ? 'soft' : 'ghost'"
            @click="activeTab = 'variant'"
          />
          <UButton
            label="По ученикам"
            icon="i-lucide-users"
            size="sm"
            :color="activeTab === 'students' ? 'primary' : 'neutral'"
            :variant="activeTab === 'students' ? 'soft' : 'ghost'"
            @click="activeTab = 'students'"
          />
        </div>
      </div>

      <UButton
        label="Обновить"
        icon="i-lucide-refresh-cw"
        color="neutral"
        variant="outline"
        :loading="activeTab === 'variant' ? loading : studentsLoading"
        @click="refreshCurrentAnalytics"
      />
      <UButton
        :label="chartsVisible ? 'Свернуть графики' : 'Показать графики'"
        :icon="chartsVisible ? 'i-lucide-chart-no-axes-column' : 'i-lucide-chart-column'"
        color="neutral"
        variant="ghost"
        @click="toggleCharts"
      />

      <div
        v-if="activeTab === 'variant'"
        class="flex flex-col gap-3 sm:flex-row sm:items-end"
      >
        <UFormField
          label="Вариант"
          class="w-full sm:w-72"
        >
          <USelectMenu
            v-model="variantId"
            :items="variantItems"
            value-key="value"
            placeholder="Поиск варианта…"
            icon="i-lucide-file-text"
            :search-input="{ placeholder: 'Введите название или предмет…', variant: 'none' }"
            :disabled="!variantItems.length"
            class="w-full"
            @update:model-value="focusedAssignmentId = null"
          >
            <template #leading>
              <span
                class="size-2 rounded-full shrink-0"
                :class="variantDotClass(selectedVariantItem)"
              />
            </template>
            <template #item-leading="{ item }">
              <span
                class="size-2 rounded-full shrink-0"
                :class="variantDotClass(item)"
              />
            </template>
            <template #item-label="{ item }">
              <span class="flex min-w-0 items-baseline gap-1.5">
                <span class="truncate">{{ item.label }}</span>
                <span
                  v-if="variantSubjectLabel(item)"
                  class="text-xs text-muted truncate"
                >
                  {{ variantSubjectLabel(item) }}
                </span>
              </span>
            </template>
          </USelectMenu>
        </UFormField>

        <UFormField
          label="Группа"
          class="w-full sm:w-60"
        >
          <USelectMenu
            v-model="groupId"
            :items="groupItems"
            value-key="value"
            placeholder="Поиск группы…"
            icon="i-lucide-users"
            :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
            :disabled="!groupItems.length || groupItems.length <= 1"
            class="w-full"
            @update:model-value="focusedAssignmentId = null"
          />
        </UFormField>

        <UPopover>
          <UButton
            label="Цвета"
            icon="i-lucide-palette"
            color="neutral"
            variant="soft"
            :trailing-icon="hasOverrides ? 'i-lucide-circle-dot' : undefined"
          />
          <template #content>
            <div class="w-80 p-3">
              <div class="mb-2 flex items-center justify-between">
                <p class="text-sm font-medium text-highlighted">
                  Цвета предметов
                </p>
                <UButton
                  v-if="hasOverrides"
                  label="Сбросить"
                  icon="i-lucide-rotate-ccw"
                  color="neutral"
                  variant="ghost"
                  size="xs"
                  @click="resetAll"
                />
              </div>
              <p class="mb-3 text-xs text-muted">
                Цвет подсвечивает варианты предмета в списке и заголовке.
              </p>
              <div
                v-if="!subjectCatalog.length"
                class="text-sm text-muted"
              >
                Справочник предметов пуст.
              </div>
              <ul
                v-else
                class="space-y-2"
              >
                <li
                  v-for="subject in subjectCatalog"
                  :key="subject.code"
                  class="flex items-center justify-between gap-2"
                >
                  <span class="flex min-w-0 items-center gap-2 text-sm text-toned">
                    <span
                      class="size-2.5 rounded-full shrink-0"
                      :class="colorStyle(subject.code).dot"
                    />
                    <span class="truncate">{{ subject.name }}</span>
                  </span>
                  <span class="flex gap-1">
                    <button
                      v-for="key in SUBJECT_COLOR_KEYS"
                      :key="key"
                      type="button"
                      class="size-5 rounded-full transition-transform hover:scale-110"
                      :class="[
                        colorKeyFor(subject.code) === key
                          ? 'ring-2 ring-highlighted ring-offset-1 ring-offset-default'
                          : '',
                        colorStyleOverride(key)
                      ]"
                      :title="key"
                      @click="setColor(subject.code, key)"
                    />
                  </span>
                </li>
              </ul>
            </div>
          </template>
        </UPopover>
      </div>

      <div
        v-else
        class="flex flex-col gap-3 sm:flex-row sm:items-end"
      >
        <UFormField
          label="Группа"
          class="w-full sm:w-60"
        >
          <USelectMenu
            v-model="studentGroupId"
            :items="studentGroupItems"
            value-key="value"
            placeholder="Все группы"
            icon="i-lucide-users"
            :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
            :disabled="studentGroupItems.length <= 1"
            class="w-full"
          />
        </UFormField>
        <UFormField
          label="Предмет"
          class="w-full sm:w-56"
        >
          <USelectMenu
            v-model="studentSubject"
            :items="studentSubjectItems"
            value-key="value"
            placeholder="Все предметы"
            icon="i-lucide-book-open"
            class="w-full"
          />
        </UFormField>
        <UInput
          v-model="studentsSearch"
          placeholder="Поиск по ученику"
          icon="i-lucide-search"
          aria-label="Поиск по ученику"
          class="w-full sm:w-56"
        />
        <UButton
          label="Обновить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="soft"
          :loading="studentsLoading"
          @click="loadStudents()"
        />
      </div>
    </div>

    <div
      v-if="focusedAssignment && activeTab === 'variant'"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2"
    >
      <div class="flex items-center gap-2 text-sm">
        <UIcon
          name="i-lucide-filter"
          class="size-4 shrink-0 text-primary"
        />
        <span class="text-highlighted">
          {{ focusedAssignment.variant_title ?? `Вариант #${focusedAssignment.test_template_id}` }}
          <span class="text-muted">
            · {{ focusedAssignment.group_id != null
              ? `Группа: ${focusedAssignment.group_name ?? focusedAssignment.group_id}`
              : `Ученик: ${focusedAssignment.student_username ?? focusedAssignment.student_id}` }}
          </span>
        </span>
      </div>
      <UButton
        label="Показать все"
        icon="i-lucide-x"
        color="neutral"
        variant="ghost"
        size="xs"
        @click="focusedAssignmentId = null"
      />
    </div>

    <UAlert
      v-if="errorMessage && activeTab === 'variant'"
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

    <template v-else-if="!errorMessage && activeTab === 'variant' && !assignments.length">
      <div class="rounded-xl border border-dashed border-default p-10 text-center">
        <UIcon
          name="i-lucide-calendar-clock"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          Назначений пока нет
        </p>
        <p class="text-sm text-muted mt-1">
          Назначьте вариант, чтобы отслеживать результаты учеников.
        </p>
        <UButton
          class="mt-4"
          label="К назначениям"
          icon="i-lucide-calendar-plus"
          color="primary"
          to="/dashboard/assignments"
        />
      </div>
    </template>

    <template v-else-if="!errorMessage && activeTab === 'variant' && analytics">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ assignedCount }}
          </p>
          <p class="text-sm text-muted">
            Всего учеников
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ chartFinished.length }}
          </p>
          <p class="text-sm text-muted">
            Сдали работу
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averageScoreLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний первичный
          </p>
        </UCard>
        <UCard>
          <p
            class="text-3xl font-semibold"
            :class="averageTestScore == null ? 'text-muted' : 'text-primary'"
          >
            {{ averageTestScoreLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний тестовый
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ analytics.max_score }}
          </p>
          <p class="text-sm text-muted">
            Максимум первичных
          </p>
        </UCard>
      </div>

      <section
        v-if="chartFinished.length && chartsVisible"
        class="space-y-3"
      >
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <h2 class="text-lg font-semibold text-highlighted">
            Графики
          </h2>
          <p class="text-xs text-muted">
            Считаются по последней попытке каждого ученика. Первичный и тестовый баллы показаны отдельно.
          </p>
        </div>

        <div class="grid gap-4 lg:grid-cols-2">
          <AnalyticsChartCard
            v-if="primaryDistribution.counts.length"
            title="Распределение первичных баллов"
            subtitle="Сколько учеников набрали каждый балл."
            icon="i-lucide-chart-column"
          >
            <AnalyticsBarChart
              :data="primaryDistributionData"
              :options="barChartOptions({ integerTicks: true, showLegend: false })"
              :height="270"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="hasTestScores && testDistribution.counts.length"
            title="Распределение тестовых баллов"
            subtitle="Шкала перевода, шаг 5 баллов."
            icon="i-lucide-chart-column"
          >
            <AnalyticsBarChart
              :data="testDistributionData"
              :options="barChartOptions({ integerTicks: true, showLegend: false })"
              :height="270"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="taskChartStats.length"
            title="Выполнение заданий"
            subtitle="Доли верных, частичных и неверных ответов по позициям варианта."
            icon="i-lucide-chart-bar-big"
          >
            <AnalyticsBarChart
              :data="taskCompletionData"
              :options="barChartOptions({ stacked: true, showLegend: true, maxY: 100, integerTicks: false })"
              :height="300"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="taskChartStats.length"
            title="Средний балл по заданиям"
            subtitle="Набранные баллы в процентах от максимума (с учётом всех учеников)."
            icon="i-lucide-chart-no-axes-column"
          >
            <AnalyticsBarChart
              :data="taskScoreData"
              :options="barChartOptions({ maxY: 100, integerTicks: false, showLegend: false })"
              :height="300"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="timelinePoints.length"
            title="Баллы во времени"
            subtitle="Средний балл по дням сдачи; тестовая шкала — на правой оси."
            icon="i-lucide-chart-line"
            class="lg:col-span-2"
          >
            <AnalyticsLineChart
              :data="timelineData"
              :options="lineChartOptions({ dualAxis: hasTestScores, showLegend: true })"
              :height="280"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="timeSpentBuckets.some(count => count > 0)"
            title="Время выполнения"
            subtitle="Сколько учеников решили вариант за указанный интервал."
            icon="i-lucide-timer"
          >
            <AnalyticsBarChart
              :data="timeSpentData"
              :options="barChartOptions({ showLegend: false })"
              :height="270"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="scatterPoints.length"
            title="Время и результат"
            subtitle="Каждая точка — ученик: время решения и первичный балл."
            icon="i-lucide-scatter-chart"
          >
            <AnalyticsScatterChart
              :data="timeScoreData"
              :options="scatterChartOptions()"
              :height="270"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            v-if="taskChartStats.length"
            title="Решено / не решено"
            subtitle="Суммарно по всем заданиям и ученикам."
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
        v-else-if="!chartFinished.length"
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Графики появятся после первой сдачи"
        description="Как только ученики завершат попытки, здесь появятся распределение баллов, выполнение заданий и динамика."
      />
      <UAlert
        v-else
        color="neutral"
        variant="subtle"
        icon="i-lucide-chart-column"
        title="Графики скрыты"
        description="Разверните графики, чтобы увидеть распределение баллов, выполнение заданий и динамику."
        :actions="[{ label: 'Показать графики', icon: 'i-lucide-chart-column', onClick: showCharts }]"
      />

      <UCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                v-if="analytics.subject"
                :label="subjectName(analytics.subject, subjectCatalog)"
                :class="colorStyle(analytics.subject).badge"
                icon="i-lucide-book-open"
              />
              <UBadge
                v-if="analytics.mode"
                :label="analytics.mode === 'trainer' ? 'Тренажёр' : (analytics.mode === 'simulation' ? 'Станция КЕГЭ' : 'Проверочная')"
                :icon="analytics.mode === 'trainer' ? 'i-lucide-dumbbell' : (analytics.mode === 'simulation' ? 'i-lucide-monitor-check' : 'i-lucide-clipboard-check')"
                :color="analytics.mode === 'trainer' ? 'primary' : (analytics.mode === 'simulation' ? 'info' : 'neutral')"
                variant="subtle"
              />
              <span class="text-sm text-muted">
                {{ analytics.variant_title ?? `Вариант #${analytics.test_template_id}` }}
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-3">
              <UInput
                v-model="search"
                placeholder="Поиск по ученику"
                icon="i-lucide-search"
                aria-label="Поиск по ученику"
                size="sm"
                class="w-full sm:w-52"
              />
              <UButton
                label="Обновить"
                icon="i-lucide-refresh-cw"
                color="neutral"
                variant="soft"
                size="sm"
                :loading="loading"
                @click="loadAnalytics()"
              />
              <div class="flex flex-wrap items-center gap-3 text-xs text-muted">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-success" /> верно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-warning" /> частично
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-error" /> неверно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-elevated border border-default" /> нет ответа
                </span>
              </div>
            </div>
          </div>
        </template>

        <div
          v-if="!scopedSubmissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-users"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Никого нет
          </p>
          <p class="text-sm text-muted mt-1">
            Вариант ещё никому не назначен в этом срезе.
          </p>
        </div>
        <div
          v-else-if="!displayedSubmissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-user-search"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Ничего не найдено
          </p>
          <p class="text-sm text-muted mt-1">
            Измените поисковый запрос.
          </p>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th class="sticky left-0 z-10 bg-default px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Ученик
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Балл
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Тест
                </th>
                <th
                  v-for="task in analytics.tasks"
                  :key="task.order"
                  class="px-1 py-2 text-center text-xs font-medium text-muted"
                  :title="`Задание ${task.order} (№${task.number})`"
                >
                  {{ task.order }}
                </th>
                <th class="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              <template
                v-for="(submission, index) in displayedSubmissions"
                :key="`${submission.assignment_id}-${submission.student_id}`"
              >
                <tr
                  v-if="showGroupColumn && (index === 0 || displayedSubmissions[index - 1]?.group_name !== submission.group_name)"
                  class="bg-elevated"
                >
                  <td
                    :colspan="analytics.tasks.length + 4"
                    class="px-3 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted"
                  >
                    {{ submission.group_name ?? 'Без группы' }}
                  </td>
                </tr>
                <tr>
                  <td class="sticky left-0 z-10 bg-default px-3 py-2 whitespace-nowrap">
                    <p class="font-medium text-highlighted">
                      {{ submission.username }}
                    </p>
                    <p class="text-xs text-muted">
                      <template v-if="submission.is_finished">
                        Сдано · попыток: {{ submission.attempts_count }}
                      </template>
                      <template v-else-if="submission.has_attempt">
                        В процессе · попыток: {{ submission.attempts_count }}
                      </template>
                      <template v-else>
                        Не приступал
                      </template>
                    </p>
                  </td>
                  <td class="px-3 py-2 whitespace-nowrap font-mono text-toned">
                    <template v-if="submission.score != null">
                      {{ submission.score }}/{{ analytics.max_score }}
                    </template>
                    <template v-else>
                      —
                    </template>
                  </td>
                  <td class="px-3 py-2 whitespace-nowrap font-mono text-toned">
                    <template v-if="submission.test_score != null">
                      {{ submission.test_score }}
                    </template>
                    <template v-else>
                      —
                    </template>
                  </td>
                  <td
                    v-for="task in analytics.tasks"
                    :key="task.order"
                    class="px-1 py-2"
                  >
                    <div class="flex min-w-12 flex-col items-center gap-1">
                      <span
                        class="block h-5 w-5 cursor-help rounded-xs"
                        role="img"
                        :class="statusColor(submission.statuses[String(task.order)])"
                        :title="statusTitle(task.order, submission)"
                        :aria-label="statusTitle(task.order, submission)"
                      />
                      <span
                        v-if="!submission.is_finished && submission.mode !== 'trainer' && submission.answers?.[String(task.order)]"
                        class="max-w-24 truncate text-[10px] text-muted"
                        :title="submission.answers[String(task.order)]"
                      >
                        {{ submission.answers[String(task.order)] }}
                      </span>
                      <span
                        v-if="!submission.is_finished && submission.mode !== 'trainer' && submission.statuses[String(task.order)]"
                        class="text-[10px] font-medium"
                        :class="statusTextColor(submission.statuses[String(task.order)])"
                      >
                        {{ statusLabel(submission.statuses[String(task.order)]) }}
                      </span>
                    </div>
                  </td>
                  <td class="px-3 py-2 text-right">
                    <div class="flex items-center justify-end gap-1">
                      <UButton
                        v-if="hasCriteriaData"
                        label="Критерии"
                        icon="i-lucide-list-checks"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        @click="openStudentCriteria(submission)"
                      />
                      <UButton
                        icon="i-lucide-chart-line"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        aria-label="Успеваемость ученика"
                        title="Успеваемость ученика"
                        @click="openStudentCard(submission)"
                      />
                      <UButton
                        label="Разбор"
                        icon="i-lucide-search"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        :disabled="!submission.has_attempt"
                        @click="openReview(submission)"
                      />
                      <UButton
                        label="Проверить"
                        icon="i-lucide-clipboard-check"
                        color="primary"
                        variant="ghost"
                        size="xs"
                        :disabled="!submission.has_attempt"
                        :to="reviewQueueLink(submission)"
                      />
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </UCard>

      <UCard v-if="criteriaLoading || hasCriteriaData">
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="font-semibold text-highlighted">
                Критерии Части 2
              </h2>
              <p class="text-sm text-muted">
                Где чаще всего теряются баллы по проверенным развёрнутым ответам.
              </p>
            </div>
            <UBadge
              v-if="criteria"
              :label="`Проверок: ${criteria.reviews_count}`"
              color="neutral"
              variant="subtle"
              icon="i-lucide-clipboard-check"
            />
          </div>
        </template>

        <div
          v-if="criteriaLoading"
          class="flex items-center justify-center py-8"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <div
          v-else
          class="grid gap-6 lg:grid-cols-2"
        >
          <div>
            <h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
              Статистика по критериям
            </h3>
            <div
              v-if="criteriaStats.length"
              class="overflow-x-auto"
            >
              <table class="w-full text-sm">
                <thead>
                  <tr class="text-muted">
                    <th class="px-2 py-2 text-left font-medium">
                      Задание
                    </th>
                    <th class="px-2 py-2 text-left font-medium">
                      Критерий
                    </th>
                    <th class="px-2 py-2 text-right font-medium">
                      Баллы
                    </th>
                    <th class="px-2 py-2 text-right font-medium">
                      Доля потерь
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="stat in criteriaStats"
                    :key="`${stat.task_number}-${stat.criterion_code}`"
                    class="border-t border-default"
                  >
                    <td class="px-2 py-2 whitespace-nowrap text-muted">
                      №{{ stat.task_number }}
                    </td>
                    <td class="px-2 py-2 text-toned">
                      {{ stat.criterion_title ?? stat.criterion_code ?? '—' }}
                      <span class="block text-xs text-muted">проверок: {{ stat.reviews_count }}</span>
                    </td>
                    <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                      {{ stat.points }}/{{ stat.max_points }}
                    </td>
                    <td class="px-2 py-2 text-right whitespace-nowrap">
                      <UBadge
                        :label="`${stat.loss_share_percent}%`"
                        :color="stat.loss_share_percent >= 25 ? 'error' : stat.loss_share_percent >= 10 ? 'warning' : 'neutral'"
                        variant="subtle"
                      />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p
              v-else
              class="text-sm text-muted"
            >
              Проверенных работ по критериям пока нет.
            </p>
          </div>

          <div>
            <h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
              Типовые причины снятия баллов
            </h3>
            <ul
              v-if="criteriaReasonsList.length"
              class="space-y-2"
            >
              <li
                v-for="reason in criteriaReasonsList"
                :key="reason.reason"
                class="flex items-start justify-between gap-3 rounded-lg border border-default px-3 py-2"
              >
                <div class="min-w-0">
                  <p class="text-sm text-toned">
                    {{ reason.reason }}
                  </p>
                  <p class="text-xs text-muted">
                    замечаний: {{ reason.count }} · снято: {{ Math.abs(reason.points_delta) }} б.
                  </p>
                </div>
                <UBadge
                  :label="`${reason.share_percent}%`"
                  color="warning"
                  variant="subtle"
                />
              </li>
            </ul>
            <p
              v-else
              class="text-sm text-muted"
            >
              Типовых причин пока нет.
            </p>
          </div>
        </div>
      </UCard>
    </template>

    <template v-else-if="activeTab === 'students'">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ studentsData?.students.length ?? 0 }}
          </p>
          <p class="text-sm text-muted">
            Всего учеников
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ studentsWithAttempts.length }}
          </p>
          <p class="text-sm text-muted">
            Сдавали варианты
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ studentsAverageScoreLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний первичный
          </p>
        </UCard>
        <UCard>
          <p
            class="text-3xl font-semibold"
            :class="studentsAverageTestScore == null ? 'text-muted' : 'text-primary'"
          >
            {{ studentsAverageTestLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний тестовый
          </p>
        </UCard>
      </div>

      <div
        v-if="studentsLoading"
        class="flex items-center justify-center py-16"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-7 animate-spin text-muted"
        />
      </div>

      <UAlert
        v-else-if="studentsError"
        color="error"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        :description="studentsError"
        :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => loadStudents() }]"
      />

      <template v-else>
        <section
          v-if="chartsVisible && hasStudentsCharts"
          class="space-y-3"
        >
          <div class="flex flex-wrap items-baseline justify-between gap-2">
            <h2 class="text-lg font-semibold text-highlighted">
              Графики
            </h2>
            <p class="text-xs text-muted">
              Средние баллы и активность учеников по выбранному срезу.
            </p>
          </div>

          <div class="grid gap-4 lg:grid-cols-2">
            <AnalyticsChartCard
              v-if="topStudents.length"
              title="Средний балл учеников"
              subtitle="Топ-12 по среднему первичному баллу за завершённые попытки."
              icon="i-lucide-chart-no-axes-column-increasing"
            >
              <AnalyticsBarChart
                :data="topStudentsData"
                :options="barChartOptions({ horizontal: true, showLegend: false, integerTicks: false })"
                :height="topStudentsChartHeight"
              />
            </AnalyticsChartCard>

            <AnalyticsChartCard
              v-if="studentsData?.students.length"
              title="Кто уже приступил"
              subtitle="Ученики с хотя бы одной попыткой и без попыток."
              icon="i-lucide-pie-chart"
            >
              <AnalyticsDoughnutChart
                :data="studentsActivityData"
                :options="doughnutChartOptions()"
                :height="270"
              />
            </AnalyticsChartCard>
          </div>
        </section>

        <UAlert
          v-else-if="chartsVisible"
          color="neutral"
          variant="subtle"
          icon="i-lucide-chart-column"
          title="Данных для графиков пока нет"
          description="Графики появятся, когда в выбранном срезе будут ученики."
        />
        <UAlert
          v-else-if="hasStudentsCharts"
          color="neutral"
          variant="subtle"
          icon="i-lucide-chart-column"
          title="Графики скрыты"
          description="Разверните графики, чтобы увидеть средние баллы и активность учеников."
          :actions="[{ label: 'Показать графики', icon: 'i-lucide-chart-column', onClick: showCharts }]"
        />

        <UCard>
          <template #header>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 class="font-semibold text-highlighted">
                  Ученики
                </h2>
                <p class="text-sm text-muted">
                  Нажмите «Открыть», чтобы посмотреть графики и разбор каждой попытки.
                </p>
              </div>
              <UBadge
                :label="`Показано: ${filteredStudents.length}`"
                color="neutral"
                variant="subtle"
                icon="i-lucide-users"
              />
            </div>
          </template>

          <div
            v-if="!studentsData?.students.length"
            class="py-10 text-center"
          >
            <UIcon
              name="i-lucide-user-search"
              class="size-10 text-muted mx-auto mb-3"
            />
            <p class="font-medium text-highlighted">
              Учеников нет
            </p>
            <p class="text-sm text-muted mt-1">
              В выбранной группе и предмете пока нет учеников.
            </p>
          </div>

          <div
            v-else-if="!filteredStudents.length"
            class="py-10 text-center"
          >
            <UIcon
              name="i-lucide-user-search"
              class="size-10 text-muted mx-auto mb-3"
            />
            <p class="font-medium text-highlighted">
              Ничего не найдено
            </p>
            <p class="text-sm text-muted mt-1">
              Измените поисковый запрос.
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
                    Ученик
                  </th>
                  <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                    Группы
                  </th>
                  <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                    Попыток
                  </th>
                  <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                    Сдано
                  </th>
                  <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                    Средний
                  </th>
                  <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                    Тестовый
                  </th>
                  <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                    Ср. время
                  </th>
                  <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                    Последняя активность
                  </th>
                  <th class="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in filteredStudents"
                  :key="row.student_id"
                  class="border-t border-default"
                >
                  <td class="px-3 py-2 whitespace-nowrap">
                    <p class="font-medium text-highlighted">
                      {{ row.username }}
                    </p>
                    <p
                      v-if="!row.is_active"
                      class="text-xs text-warning"
                    >
                      заблокирован
                    </p>
                  </td>
                  <td class="px-3 py-2 text-muted">
                    {{ row.groups.map(group => group.name).join(', ') || '—' }}
                  </td>
                  <td class="px-3 py-2 text-right font-mono text-toned">
                    {{ row.attempts_count }}
                  </td>
                  <td class="px-3 py-2 text-right font-mono text-toned">
                    {{ row.finished_attempts }}
                  </td>
                  <td class="px-3 py-2 text-right font-mono text-toned">
                    {{ row.average_score ?? '—' }}
                  </td>
                  <td
                    class="px-3 py-2 text-right font-mono"
                    :class="row.average_test_score == null ? 'text-muted' : 'text-toned'"
                  >
                    {{ row.average_test_score ?? '—' }}
                  </td>
                  <td class="px-3 py-2 text-right text-muted whitespace-nowrap">
                    {{ formatMinutes(row.average_execution_time_minutes) }}
                  </td>
                  <td class="px-3 py-2 text-muted whitespace-nowrap">
                    {{ formatDateTime(row.last_activity) }}
                  </td>
                  <td class="px-3 py-2 text-right">
                    <UButton
                      label="Открыть"
                      icon="i-lucide-arrow-right"
                      trailing
                      color="primary"
                      variant="ghost"
                      size="xs"
                      :to="`/dashboard/students/${row.student_id}`"
                    />
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </UCard>
      </template>
    </template>

    <UModal
      v-model:open="reviewOpen"
      :title="reviewStudent ? `Попытка: ${reviewStudent}` : 'Разбор попытки'"
      :ui="{ content: 'max-w-3xl' }"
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
        />
      </template>
    </UModal>

    <UModal
      v-model:open="studentCriteriaOpen"
      :title="`Динамика по критериям: ${studentCriteriaStudent}`"
      :ui="{ content: 'max-w-2xl' }"
    >
      <template #body>
        <div
          v-if="studentCriteriaLoading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <div
          v-else-if="!studentCriteria?.points.length"
          class="py-8 text-center"
        >
          <UIcon
            name="i-lucide-clipboard-x"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="text-sm text-muted">
            У ученика пока нет проверенных развёрнутых ответов по критериям.
          </p>
        </div>
        <div
          v-else
          class="space-y-4"
        >
          <div
            v-for="entry in studentCriteria.points"
            :key="entry.attempt_id"
            class="rounded-lg border border-default p-3"
          >
            <div class="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span class="text-sm font-medium text-highlighted">
                {{ entry.variant_title ?? `Вариант #${entry.test_template_id}` }}
              </span>
              <span class="text-xs text-muted">
                {{ formatDateTime(entry.finished_at) }}
                <template v-if="entry.score != null"> · {{ entry.score }} б.</template>
                <template v-if="entry.test_score != null"> · тест: {{ entry.test_score }}</template>
              </span>
            </div>
            <div class="space-y-1">
              <div
                v-for="(point, pointIndex) in entry.criteria"
                :key="pointIndex"
                class="flex items-center justify-between gap-3 text-sm"
              >
                <span class="min-w-0 truncate text-toned">
                  {{ point.criterion_title ?? point.criterion_code ?? 'Критерий' }}
                </span>
                <UBadge
                  :label="`${point.points}/${point.max_points}`"
                  :color="point.points >= point.max_points ? 'success' : point.points > 0 ? 'warning' : 'error'"
                  variant="subtle"
                />
              </div>
            </div>
          </div>
        </div>
      </template>
    </UModal>

    <StudentAnalyticsModal
      v-model:open="studentCardOpen"
      :student-id="studentCardId"
      :username="studentCardName"
    />
  </div>
</template>
