<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  AnalyticsStudentRow,
  AnalyticsStudentsResponse,
  AssignmentResponse,
  AttemptDetail,
  CriteriaAnalytics,
  CriteriaReasons,
  GroupResponse,
  StudentCriteriaAnalytics,
  Subject
} from '~/types/api'
import type { SubjectColorKey } from '~/utils/subjectColors'

import VariantOverview from '~/components/analytics/VariantOverview.vue'
import AnalyticsDynamics from '~/components/analytics/Dynamics.vue'
import { attemptCountsCaption } from '~/utils/attemptStats'
import { SUBJECT_COLOR_KEYS, SUBJECT_COLOR_STYLES } from '~/utils/subjectColors'
import {
  CHART_COLORS,
  barChartOptions,
  formatMinutes
} from '~/utils/charts'
import {
  BEST_BY_TASK_LABEL,
  MODE_FILTER_OPTIONS,
  SCOPE_OPTIONS,
  STATUS_FILTER_OPTIONS,
  assignmentMatchesMode,
  attemptRuleHint,
  attemptRuleOptions,
  clampPageSizeToOptions,
  isRealAttemptId,
  pruneDependentVariantFilters,
  resolveAnalyticsTab,
  reviewQueueLink,
  safePageSizeOptions,
  studentActivitySummary,
  type AnalyticsTab
} from '~/utils/analyticsOverview'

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
const activeTab = ref<AnalyticsTab>(resolveAnalyticsTab(route.query as Record<string, unknown>))

/**
 * Динамика из deep-link `?assignment=…`: сразу открываем это назначение, чтобы
 * переход со страницы «Назначения» работал и на вкладке «Динамика».
 */
const dynamicsInitialAssignmentId = computed(() => {
  const value = Number(route.query.assignment)
  return Number.isFinite(value) && value > 0 ? value : null
})

const {
  variantId,
  scopeMode,
  selectedAssignmentId,
  groupId,
  selectedStudentIds,
  attemptRule,
  bestByTask,
  statusFilter,
  modeFilter,
  dateFrom,
  dateTo,
  pageSize,
  analytics,
  loading,
  errorMessage,
  refreshErrorMessage,
  loadAnalytics,
  retry,
  resetOverviewFilters,
  onOverviewPageChange
} = useVariantOverview({
  analyticsApi,
  activeTab,
  pruneDependentFilters: pruneOverviewFilters
})
const studentCatalog = ref<Array<{ student_id: string, username: string }>>([])
const studentCatalogLoading = ref(false)
const studentCatalogError = ref('')
const catalogLoading = ref(false)
const catalogLoaded = ref(false)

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

const variantAssignments = computed(() => {
  const vid = variantId.value
  if (vid == null || vid === '') {
    return assignments.value
  }
  return assignments.value.filter(assignment => String(assignment.test_template_id) === vid)
})

// Назначения выбранного варианта с учётом фильтра режима: backend применяет mode
// вместе с assignment_id, поэтому несовместимые пары давали бы пустой срез.
const modeAssignments = computed(() =>
  variantAssignments.value.filter(assignment =>
    assignmentMatchesMode(assignment.mode, modeFilter.value)
  )
)

// Назначения выбранного варианта: конкретное назначение в фильтре области.
const assignmentItems = computed(() =>
  modeAssignments.value
    .map((assignment) => {
      const target = assignment.group_id != null
        ? assignment.group_name ?? `Группа #${assignment.group_id}`
        : assignment.student_username ?? assignment.student_id ?? 'Ученик'
      const rules = ` · назначение #${assignment.id}`
      return {
        value: String(assignment.id),
        label: `${target}${rules}`
      }
    })
    .sort((a, b) => a.label.localeCompare(b.label))
)

// Группы, которым назначен выбранный вариант (первый пункт — «все группы»).
const groupItems = computed(() => {
  const seen = new Map<string, string>()
  for (const assignment of modeAssignments.value) {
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
  return [{ value: '0', label: 'Выберите группу' }, ...groups]
})

const studentItems = computed(() =>
  studentCatalog.value.map(student => ({
    value: student.student_id,
    label: student.username
  }))
)

/**
 * Доступные учителю/админу ученики (созданные + участники своих групп) —
 * `/analytics/students` отдаёт полный доступный состав, в отличие от `/users/`,
 * который для учителя ограничен только созданными им аккаунтами.
 */
async function loadAllStudents() {
  studentCatalogLoading.value = true
  studentCatalogError.value = ''
  try {
    const result = await analyticsApi.students()
    studentCatalog.value = result.students
      .map(student => ({
        student_id: student.student_id,
        username: student.username
      }))
      .sort((a, b) => a.username.localeCompare(b.username))
  } catch (err) {
    studentCatalog.value = []
    studentCatalogError.value = apiErrorMessage(err, 'Не удалось загрузить список учеников')
  } finally {
    studentCatalogLoading.value = false
  }
}

async function load() {
  catalogLoading.value = true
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
    catalogLoaded.value = true

    // Фокус на конкретном назначении (переход со страницы «Назначения»).
    const queryAssignment = Number(route.query.assignment)
    let focusedAssignment: AssignmentResponse | null = null
    if (Number.isFinite(queryAssignment) && queryAssignment > 0) {
      focusedAssignment = assignments.value.find(item => item.id === queryAssignment) ?? null
      if (focusedAssignment) {
        scopeMode.value = 'assignment'
        // Сначала режим: синхронный prune при смене variantId должен видеть
        // актуальный список назначений выбранного режима.
        modeFilter.value = focusedAssignment.mode === 'trainer' ? 'trainer' : 'control'
        selectedAssignmentId.value = String(focusedAssignment.id)
        variantId.value = String(focusedAssignment.test_template_id)
      }
    }

    if (variantId.value == null || variantId.value === '') {
      const queryVariant = Number(route.query.variant)
      variantId.value = Number.isFinite(queryVariant) && queryVariant > 0
        ? String(queryVariant)
        : variantItems.value[0]?.value
    }
    if (!focusedAssignment) {
      const queryGroup = Number(route.query.group)
      if (Number.isFinite(queryGroup) && queryGroup > 0) {
        scopeMode.value = 'group'
        groupId.value = String(queryGroup)
      }
    }
  } catch (err) {
    catalogLoaded.value = false
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить назначения')
  } finally {
    catalogLoading.value = false
  }
  // На вкладке «Вариант» аналитика подтянется по watch на фильтры;
  // на вкладке «Ученики» загрузка варианта не блокирует экран.
}

/**
 * «Повторить» после ошибки аналитики перечитывает срез (loadAnalytics),
 * а не только справочник назначений; если справочник не загрузился — грузим его.
 */
async function retryCurrentError() {
  if (catalogLoaded.value) {
    await retry()
  } else {
    await load()
  }
}

onMounted(load)
onMounted(loadGroups)
onMounted(loadAllStudents)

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

async function refreshCurrentAnalytics() {
  if (activeTab.value === 'variant') {
    if (!catalogLoaded.value || variantId.value == null || variantId.value === '') {
      await load()
      return
    }
    await loadAnalytics()
  } else {
    await loadStudents()
  }
}

function toggleCharts() {
  chartsVisible.value = !chartsVisible.value
}

function showCharts() {
  chartsVisible.value = true
}

/** Сбрасывает назначение/группу, которых нет в списках выбранного варианта/режима. */
function pruneOverviewFilters() {
  const next = pruneDependentVariantFilters(
    {
      selectedAssignmentId: selectedAssignmentId.value,
      groupId: groupId.value
    },
    assignmentItems.value.map(item => item.value),
    groupItems.value.map(item => item.value)
  )
  selectedAssignmentId.value = next.selectedAssignmentId
  groupId.value = next.groupId
}

/**
 * Критерии Части 2 API поддерживает только вариант/назначение/группу.
 * Для остальных срезов («без группы», выбранные ученики) карточка скрывается,
 * чтобы не выдавать variant-wide статистику за выбранный срез.
 */
const criteriaScopeKey = computed(() => {
  const source = analytics.value
  if (!source) {
    return null
  }
  if (scopeMode.value === 'all') {
    return { testTemplateId: source.test_template_id }
  }
  if (scopeMode.value === 'assignment' && selectedAssignmentId.value) {
    return {
      testTemplateId: source.test_template_id,
      assignmentId: Number(selectedAssignmentId.value)
    }
  }
  if (scopeMode.value === 'group' && groupId.value !== '0') {
    return {
      testTemplateId: source.test_template_id,
      groupId: Number(groupId.value)
    }
  }
  return null
})

const criteriaScopeLabel = computed(() => {
  if (scopeMode.value === 'all') {
    return 'варианту целиком (все назначения)'
  }
  if (scopeMode.value === 'assignment') {
    return 'выбранному назначению целиком'
  }
  if (scopeMode.value === 'group') {
    return 'выбранной группе целиком'
  }
  return ''
})

const criteriaScopeNote = computed(() =>
  criteriaScopeKey.value
    ? `Критерии считаются по ${criteriaScopeLabel.value}; фильтры режима, периода, статуса, учеников и правила попыток к ним не применяются.`
    : ''
)

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewStudent = ref<string | null>(null)

// Карточка успеваемости ученика (ТЗ, раздел 12).
const studentCardOpen = ref(false)
const studentCardId = ref<string | null>(null)
const studentCardName = ref<string | null>(null)

function openStudentCard(student: { student_id: string, username: string }) {
  studentCardId.value = student.student_id
  studentCardName.value = student.username
  studentCardOpen.value = true
}

function openReviewQueue(student: { student_id: string }) {
  void navigateTo(reviewQueueLink(analytics.value?.test_template_id, student.student_id))
}

async function openAttemptReview(payload: { attemptId: string, username: string }) {
  if (!isRealAttemptId(payload.attemptId)) {
    return
  }
  reviewStudent.value = payload.username
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(payload.attemptId)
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
  const current = ++criteriaRequest
  const scope = criteriaScopeKey.value
  if (!source || !scope) {
    criteria.value = null
    criteriaReasons.value = null
    criteriaLoading.value = false
    return
  }
  criteriaLoading.value = true
  try {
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

async function openStudentCriteria(student: { student_id: string, username: string }) {
  studentCriteriaStudent.value = student.username
  studentCriteria.value = null
  studentCriteriaOpen.value = true
  studentCriteriaLoading.value = true
  try {
    studentCriteria.value = await analyticsApi.studentCriteria(
      student.student_id,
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
const chartsVisible = ref(false)
const groups = ref<GroupResponse[]>([])
const studentGroupId = ref('0')
const studentSubject = ref('all')
const studentsSearch = ref('')
const studentsData = ref<AnalyticsStudentsResponse | null>(null)
const studentsLoading = ref(false)
const studentsError = ref('')
// Ошибка фонового обновления: не скрывает последнюю удачную сводку.
const studentsRefreshError = ref('')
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

const studentsWithStatEligible = computed(
  () => (studentsData.value?.students ?? []).filter(row => row.stat_eligible_attempts_count > 0)
)

const attemptRuleSelectItems = computed(() => attemptRuleOptions(modeFilter.value))
const attemptRuleModeHint = computed(() => attemptRuleHint(modeFilter.value))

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

/** KPI «Кто уже приступил»: доля учеников с хотя бы одной попыткой. */
const studentsActivity = computed(() =>
  studentActivitySummary(studentsData.value?.students ?? [])
)

/** Безопасные размеры страницы: учитываем число заданий, чтобы не получать 422. */
const pageSizeOptions = computed(() =>
  safePageSizeOptions(
    analytics.value?.matrix.tasks.length ?? analytics.value?.tasks.length ?? 0,
    pageSize.value
  )
)

// При смене числа заданий/варианта текущий page_size может стать недопустимым:
// поджимаем к максимальному безопасному (страницу на 1 сбросит overviewFilterKey).
watch(pageSizeOptions, (options) => {
  const next = clampPageSizeToOptions(pageSize.value, options)
  if (next !== pageSize.value) {
    pageSize.value = next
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
    studentsError.value = ''
    studentsRefreshError.value = ''
  }
  try {
    const result = await analyticsApi.students({
      groupId: studentGroupId.value === '0' ? undefined : Number(studentGroupId.value),
      subject: studentSubject.value === 'all' ? undefined : studentSubject.value
    })
    if (requestId === studentsRequest) {
      studentsData.value = result
      studentsError.value = ''
      studentsRefreshError.value = ''
    }
  } catch (err) {
    if (requestId === studentsRequest) {
      const message = apiErrorMessage(err, 'Не удалось загрузить сводку по ученикам')
      if (silent && studentsData.value != null) {
        studentsRefreshError.value = message
      } else {
        studentsError.value = message
        studentsRefreshError.value = ''
        studentsData.value = null
      }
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
}, { immediate: true })

watch([studentGroupId, studentSubject], () => {
  if (activeTab.value === 'students') {
    void loadStudents()
  }
})
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div class="space-y-3">
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            Аналитика
          </h1>
          <p class="text-sm text-muted">
            {{ activeTab === 'variant'
              ? 'Последняя попытка каждого ученика по варианту, графики и группировка по группам.'
              : activeTab === 'dynamics'
                ? 'Динамика по времени: попытки ученика или агрегат группы, пересдачи и номера заданий.'
                : 'Сводка по ученикам: средние баллы, активность и переход к разбору решений.' }}
          </p>
        </div>
        <div class="inline-flex flex-wrap rounded-lg border border-default p-1">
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
          <UButton
            label="Динамика"
            icon="i-lucide-trending-up"
            size="sm"
            :color="activeTab === 'dynamics' ? 'primary' : 'neutral'"
            :variant="activeTab === 'dynamics' ? 'soft' : 'ghost'"
            @click="activeTab = 'dynamics'"
          />
        </div>
      </div>

      <div
        v-if="activeTab !== 'dynamics'"
        class="flex flex-wrap items-center gap-2"
      >
        <UButton
          label="Обновить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="outline"
          :loading="activeTab === 'variant' ? (catalogLoading || loading) : studentsLoading"
          @click="refreshCurrentAnalytics"
        />
        <UButton
          v-if="activeTab === 'students'"
          :label="chartsVisible ? 'Свернуть графики' : 'Показать графики'"
          :icon="chartsVisible ? 'i-lucide-chart-no-axes-column' : 'i-lucide-chart-column'"
          color="neutral"
          variant="ghost"
          @click="toggleCharts"
        />
      </div>
    </div>

    <div
      v-if="activeTab === 'variant'"
      class="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
    >
      <UFormField
        label="Вариант"
        class="w-full"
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
        label="Область"
        class="w-full"
      >
        <select
          v-model="scopeMode"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Область аналитики"
        >
          <option
            v-for="option in SCOPE_OPTIONS"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
      </UFormField>

      <UFormField
        v-if="scopeMode === 'assignment'"
        label="Назначение"
        class="w-full"
      >
        <USelectMenu
          v-model="selectedAssignmentId"
          :items="assignmentItems"
          value-key="value"
          placeholder="Выберите назначение"
          icon="i-lucide-clipboard-list"
          :search-input="{ placeholder: 'Группа, ученик или номер…', variant: 'none' }"
          :disabled="!assignmentItems.length"
          class="w-full"
        />
      </UFormField>

      <UFormField
        v-if="scopeMode === 'group'"
        label="Группа"
        class="w-full"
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
        />
      </UFormField>

      <UFormField
        v-if="scopeMode === 'students'"
        label="Ученики"
        class="w-full"
      >
        <USelectMenu
          v-model="selectedStudentIds"
          :items="studentItems"
          value-key="value"
          multiple
          placeholder="Выберите учеников"
          icon="i-lucide-user-check"
          :search-input="{ placeholder: 'Логин ученика…', variant: 'none' }"
          :disabled="studentCatalogLoading || !studentItems.length"
          class="w-full"
        />
        <p
          v-if="studentCatalogLoading"
          class="mt-1 text-xs text-muted"
        >
          Загрузка списка учеников…
        </p>
        <div
          v-else-if="studentCatalogError"
          class="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-md border border-error/40 px-2 py-1.5 text-xs text-error"
          role="alert"
        >
          <span>{{ studentCatalogError }}</span>
          <UButton
            label="Повторить"
            icon="i-lucide-refresh-cw"
            color="error"
            variant="outline"
            size="xs"
            @click="loadAllStudents"
          />
        </div>
      </UFormField>

      <UFormField
        label="Правило попыток"
        class="w-full"
      >
        <select
          v-model="attemptRule"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Правило выбора попытки"
          :disabled="bestByTask"
        >
          <option
            v-for="option in attemptRuleSelectItems"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
        <p
          v-if="attemptRuleModeHint"
          class="mt-1 text-xs text-muted"
        >
          {{ attemptRuleModeHint }}
        </p>
      </UFormField>

      <label class="flex max-w-xs items-start gap-2 pb-2 text-sm text-default">
        <input
          v-model="bestByTask"
          type="checkbox"
          class="mt-0.5 size-4 rounded border-default"
        >
        <span>
          Лучший результат по заданиям
          <span class="block text-xs text-muted">{{ BEST_BY_TASK_LABEL }}</span>
        </span>
      </label>

      <UFormField
        label="Статус"
        class="w-full"
      >
        <select
          v-model="statusFilter"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Фильтр статуса"
        >
          <option
            v-for="option in STATUS_FILTER_OPTIONS"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
      </UFormField>

      <UFormField
        label="Режим"
        class="w-full"
      >
        <select
          v-model="modeFilter"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Фильтр режима"
        >
          <option
            v-for="option in MODE_FILTER_OPTIONS"
            :key="option.value"
            :value="option.value"
          >
            {{ option.label }}
          </option>
        </select>
      </UFormField>

      <UFormField
        label="Период с"
        class="w-full"
      >
        <input
          v-model="dateFrom"
          type="date"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Дата начала периода"
        >
      </UFormField>
      <UFormField
        label="по"
        class="w-full"
      >
        <input
          v-model="dateTo"
          type="date"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Дата окончания периода"
        >
      </UFormField>

      <UFormField
        label="Строк на странице"
        class="w-full"
      >
        <select
          v-model.number="pageSize"
          class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          aria-label="Размер страницы"
        >
          <option
            v-for="size in pageSizeOptions"
            :key="size"
            :value="size"
          >
            {{ size }}
          </option>
        </select>
      </UFormField>

      <div class="flex flex-wrap items-center gap-2 sm:col-span-2 lg:col-span-2">
        <UButton
          label="Сбросить фильтры"
          icon="i-lucide-rotate-ccw"
          color="neutral"
          variant="ghost"
          @click="resetOverviewFilters"
        />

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
    </div>

    <div
      v-else
      class="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:grid-cols-4"
    >
      <UFormField
        label="Группа"
        class="w-full"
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
        class="w-full"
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
        class="w-full"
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

    <UAlert
      v-if="errorMessage && activeTab === 'variant'"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: retryCurrentError }]"
    />

    <UAlert
      v-if="refreshErrorMessage && activeTab === 'variant'"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="status"
      title="Не удалось обновить аналитику"
      :description="`Показаны последние загруженные данные. ${refreshErrorMessage}`"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'warning', variant: 'outline', onClick: () => loadAnalytics() }]"
    />

    <div
      v-if="activeTab === 'variant' && (catalogLoading || loading)"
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
      <VariantOverview
        :overview="analytics"
        :show-criteria-action="hasCriteriaData"
        @open-attempt="openAttemptReview"
        @open-review="openReviewQueue"
        @open-criteria="openStudentCriteria"
        @open-student="openStudentCard"
        @update:page="onOverviewPageChange"
      />

      <UCard v-if="criteriaScopeKey && (criteriaLoading || hasCriteriaData)">
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="font-semibold text-highlighted">
                Критерии Части 2
              </h2>
              <p class="text-sm text-muted">
                Где чаще всего теряются баллы по проверенным развёрнутым ответам.
              </p>
              <p
                v-if="criteriaScopeNote"
                class="mt-1 text-xs text-muted"
              >
                {{ criteriaScopeNote }}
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

    <template v-else-if="activeTab === 'dynamics'">
      <div
        v-if="catalogLoading"
        class="flex items-center justify-center py-16"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-7 animate-spin text-muted"
        />
      </div>
      <AnalyticsDynamics
        v-else
        :subjects="subjectCatalog"
        :groups="groups"
        :assignments="assignments"
        :students="studentCatalog"
        :initial-assignment-id="dynamicsInitialAssignmentId"
        @open-attempt="openAttemptReview"
      />
    </template>

    <template v-else-if="activeTab === 'students'">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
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
            Приступали
            <span class="block text-xs text-muted">есть любая попытка, включая незавершённые</span>
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ studentsWithStatEligible.length }}
          </p>
          <p class="text-sm text-muted">
            Учитывается в статистике
            <span class="block text-xs text-muted">завершённые попытки и черновики тренажёра</span>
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

      <UAlert
        v-if="studentsRefreshError && !studentsLoading"
        color="warning"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        role="status"
        title="Не удалось обновить сводку по ученикам"
        :description="`Показаны последние загруженные данные. ${studentsRefreshError}`"
        :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'warning', variant: 'outline', onClick: () => loadStudents() }]"
      />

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
              subtitle="Топ-12 по среднему первичному баллу за учитываемые в статистике попытки (завершённые попытки и черновики тренажёра; незавершённые проверочные не учитываются)."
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
              :subtitle="`Ученики с хотя бы одной попыткой: ${studentsActivity.active} из ${studentsActivity.total}. Знаменатель — все ученики выбранного среза.`"
              icon="i-lucide-user-check"
            >
              <div class="space-y-3 py-2">
                <div class="flex flex-wrap items-baseline justify-between gap-2">
                  <p class="text-3xl font-semibold text-highlighted">
                    {{ studentsActivity.active }}<span class="text-base font-normal text-muted"> / {{ studentsActivity.total }}</span>
                  </p>
                  <UBadge
                    :label="studentsActivity.percent == null ? '—' : `${studentsActivity.percent}% приступили`"
                    color="success"
                    variant="subtle"
                  />
                </div>
                <div
                  class="h-2.5 w-full overflow-hidden rounded-full bg-elevated"
                  role="progressbar"
                  :aria-valuenow="studentsActivity.active"
                  aria-valuemin="0"
                  :aria-valuemax="studentsActivity.total"
                  :aria-label="`Приступили к заданиям: ${studentsActivity.active} из ${studentsActivity.total}`"
                >
                  <div
                    class="h-full rounded-full bg-success transition-all"
                    :style="{ width: `${studentsActivity.percent ?? 0}%` }"
                  />
                </div>
                <div class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
                  <span>Есть попытки: {{ studentsActivity.active }}</span>
                  <span>Нет попыток: {{ studentsActivity.inactive }}</span>
                </div>
              </div>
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
                    Завершено
                  </th>
                  <th
                    class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap"
                    title="Учитываемые в статистике попытки: завершённые попытки и черновики тренажёра; незавершённые проверочные не учитываются"
                  >
                    Учитывается в статистике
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
                  <td
                    class="px-3 py-2 text-right font-mono text-toned"
                    :title="attemptCountsCaption(row)"
                  >
                    <span>{{ row.attempts_count }}</span>
                    <span
                      v-if="attemptCountsCaption(row)"
                      class="mt-0.5 block max-w-56 text-[10px] font-sans text-muted"
                    >
                      {{ attemptCountsCaption(row) }}
                    </span>
                  </td>
                  <td class="px-3 py-2 text-right font-mono text-toned">
                    {{ row.finished_attempts }}
                  </td>
                  <td class="px-3 py-2 text-right font-mono text-toned">
                    {{ row.stat_eligible_attempts_count }}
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
                  <td
                    class="px-3 py-2 text-right text-muted whitespace-nowrap"
                    title="Средняя длительность только по физически завершённым попыткам"
                  >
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
