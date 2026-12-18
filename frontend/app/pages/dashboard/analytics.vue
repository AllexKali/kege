<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  AnalyticsModeFilter,
  AnalyticsOverviewScope,
  AnalyticsStatusFilter,
  AnalyticsStudentRow,
  AnalyticsStudentsResponse,
  AssignmentResponse,
  AttemptDetail,
  AttemptRule,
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
  DEFAULT_ATTEMPT_RULE,
  MODE_FILTER_OPTIONS,
  SCOPE_OPTIONS,
  STATUS_FILTER_OPTIONS,
  assignmentMatchesMode,
  attemptRuleHint,
  attemptRuleOptions,
  clampPageSizeToOptions,
  defaultOverviewFilters,
  isRealAttemptId,
  isVariantOverviewTab,
  periodLabel,
  pruneDependentVariantFilters,
  resolveAnalyticsTab,
  reviewQueueLink,
  safePageSizeOptions,
  studentActivitySummary,
  type AnalyticsTab
} from '~/utils/analyticsOverview'
import {
  DEFAULT_DYNAMICS_ATTEMPT_RULE,
  DEFAULT_DYNAMICS_GRANULARITY,
  DEFAULT_DYNAMICS_MODE,
  DYNAMICS_ALL_OPTION,
  DYNAMICS_GRANULARITY_OPTIONS,
  DYNAMICS_SCOPE_OPTIONS,
  defaultDynamicsFilters,
  dynamicsAssignmentTargetApplies,
  dynamicsFiltersForAssignment,
  dynamicsGranularityLabel,
  type DynamicsFilterState
} from '~/utils/analyticsDynamics'
import {
  parseSortOption,
  sortByPreference,
  sortOptionValue
} from '~/utils/presentationSort'
import { useSortPreference } from '~/composables/useSortPreference'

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

// --- Вкладки и query ---
const analyticsTabItems = [
  { label: 'Обзор', value: 'overview', icon: 'i-lucide-file-text' },
  { label: 'Ученики', value: 'students', icon: 'i-lucide-users' },
  { label: 'Задания', value: 'tasks', icon: 'i-lucide-clipboard-list' },
  { label: 'Динамика', value: 'dynamics', icon: 'i-lucide-trending-up' }
]

watch(activeTab, (tab) => {
  if (String(route.query.tab ?? '') === tab) {
    return
  }
  void navigateTo(
    { path: route.path, query: { ...route.query, tab } },
    { replace: true }
  )
})

// --- Drawer фильтров: draft не меняет данные до «Применить» ---
const filterDrawerOpen = ref(false)
const isMobileDrawer = ref(false)
let drawerMediaQuery: MediaQueryList | null = null
function onDrawerMediaChange(event: MediaQueryListEvent) {
  isMobileDrawer.value = event.matches
}
onMounted(() => {
  drawerMediaQuery = window.matchMedia('(max-width: 767px)')
  isMobileDrawer.value = drawerMediaQuery.matches
  drawerMediaQuery.addEventListener('change', onDrawerMediaChange)
})
onBeforeUnmount(() => {
  drawerMediaQuery?.removeEventListener('change', onDrawerMediaChange)
  drawerMediaQuery = null
})

function focusFiltersButton() {
  document.getElementById('analytics-filters-button')?.focus()
}

interface OverviewDraft {
  variantId: string | undefined
  scopeMode: AnalyticsOverviewScope
  selectedAssignmentId: string
  groupId: string
  selectedStudentIds: string[]
  attemptRule: AttemptRule
  bestByTask: boolean
  statusFilter: AnalyticsStatusFilter
  modeFilter: AnalyticsModeFilter
  dateFrom: string
  dateTo: string
  pageSize: number
}

const overviewDraft = reactive<OverviewDraft>({
  variantId: undefined,
  scopeMode: 'all',
  selectedAssignmentId: '',
  groupId: '0',
  selectedStudentIds: [],
  attemptRule: DEFAULT_ATTEMPT_RULE,
  bestByTask: false,
  statusFilter: 'all',
  modeFilter: 'control',
  dateFrom: '',
  dateTo: '',
  pageSize: 50
})

const studentsDraft = reactive({
  groupId: '0',
  subject: 'all',
  search: ''
})

// Применённые фильтры динамики: страница держит состояние для chips/drawer,
// компонент динамики применяет черновик через applyFilters одним пакетом.
const dynamicsFilters = reactive<DynamicsFilterState>(defaultDynamicsFilters())
const dynamicsDraft = reactive<DynamicsFilterState>(defaultDynamicsFilters())

/** Первый доступный предмет — стандартное значение фильтра динамики. */
const defaultDynamicsSubject = computed(() => subjectCatalog.value[0]?.code ?? '')

/**
 * Deep-link `?assignment=…` применяется к фильтрам динамики один раз при
 * загрузке страницы: remount вкладки после ручных правок не перезаписывает их.
 */
const dynamicsInitialAssignmentApplied = ref(false)

let syncingDraft = false

function copyAppliedToDrafts() {
  syncingDraft = true
  try {
    overviewDraft.variantId = variantId.value
    overviewDraft.scopeMode = scopeMode.value
    overviewDraft.selectedAssignmentId = selectedAssignmentId.value
    overviewDraft.groupId = groupId.value
    overviewDraft.selectedStudentIds = [...selectedStudentIds.value]
    overviewDraft.attemptRule = attemptRule.value
    overviewDraft.bestByTask = bestByTask.value
    overviewDraft.statusFilter = statusFilter.value
    overviewDraft.modeFilter = modeFilter.value
    overviewDraft.dateFrom = dateFrom.value
    overviewDraft.dateTo = dateTo.value
    overviewDraft.pageSize = pageSize.value
    studentsDraft.groupId = studentGroupId.value
    studentsDraft.subject = studentSubject.value
    studentsDraft.search = studentsSearch.value
    Object.assign(dynamicsDraft, { ...dynamicsFilters })
  } finally {
    syncingDraft = false
  }
}

function openFilters() {
  copyAppliedToDrafts()
  filterDrawerOpen.value = true
}

function closeFiltersDrawer() {
  filterDrawerOpen.value = false
  focusFiltersButton()
}

function resetDraftToDefaults() {
  if (isVariantOverviewTab(activeTab.value)) {
    const defaults = defaultOverviewFilters()
    syncingDraft = true
    try {
      // Вариант — контекст среза, а не сбрасываемый фильтр (как в прежнем «Сбросить фильтры»).
      overviewDraft.scopeMode = defaults.scopeMode
      overviewDraft.selectedAssignmentId = defaults.selectedAssignmentId
      overviewDraft.groupId = defaults.groupId
      overviewDraft.selectedStudentIds = [...defaults.selectedStudentIds]
      overviewDraft.attemptRule = defaults.attemptRule
      overviewDraft.bestByTask = defaults.bestByTask
      overviewDraft.statusFilter = defaults.statusFilter
      overviewDraft.modeFilter = defaults.modeFilter
      overviewDraft.dateFrom = defaults.dateFrom
      overviewDraft.dateTo = defaults.dateTo
      overviewDraft.pageSize = defaults.pageSize
    } finally {
      syncingDraft = false
    }
  } else if (activeTab.value === 'students') {
    studentsDraft.groupId = '0'
    studentsDraft.subject = 'all'
    studentsDraft.search = ''
  } else {
    Object.assign(dynamicsDraft, defaultDynamicsFilters(), {
      subject: defaultDynamicsSubject.value
    })
  }
}

function applyDraftFilters() {
  if (isVariantOverviewTab(activeTab.value)) {
    // Порядок важен: mode/variant запускают синхронный prune зависимых
    // полей, поэтому назначение/группу ставим после них.
    modeFilter.value = overviewDraft.modeFilter
    variantId.value = overviewDraft.variantId
    scopeMode.value = overviewDraft.scopeMode
    selectedAssignmentId.value = overviewDraft.selectedAssignmentId
    groupId.value = overviewDraft.groupId
    selectedStudentIds.value = [...overviewDraft.selectedStudentIds]
    attemptRule.value = overviewDraft.attemptRule
    bestByTask.value = overviewDraft.bestByTask
    statusFilter.value = overviewDraft.statusFilter
    dateFrom.value = overviewDraft.dateFrom
    dateTo.value = overviewDraft.dateTo
    pageSize.value = overviewDraft.pageSize
  } else if (activeTab.value === 'students') {
    studentGroupId.value = studentsDraft.groupId
    studentSubject.value = studentsDraft.subject
    studentsSearch.value = studentsDraft.search
  } else if (activeTab.value === 'dynamics') {
    // Ручное применение фильтров: deep-link назначения больше не применяется.
    dynamicsInitialAssignmentApplied.value = true
    if (dynamicsComponentRef.value) {
      dynamicsComponentRef.value.applyFilters({ ...dynamicsDraft })
    } else {
      Object.assign(dynamicsFilters, {
        ...dynamicsDraft,
        subject: dynamicsDraft.subject || defaultDynamicsSubject.value
      })
    }
  }
  closeFiltersDrawer()
}

// Списки drawer «Обзора»/«Заданий» считаются от черновика, не от применённого среза.
const draftVariantAssignments = computed(() => {
  const vid = overviewDraft.variantId
  if (vid == null || vid === '') {
    return assignments.value
  }
  return assignments.value.filter(assignment => String(assignment.test_template_id) === vid)
})
const draftModeAssignments = computed(() =>
  draftVariantAssignments.value.filter(assignment =>
    assignmentMatchesMode(assignment.mode, overviewDraft.modeFilter)
  )
)
const draftAssignmentItems = computed(() =>
  draftModeAssignments.value
    .map((assignment) => {
      const target = assignment.group_id != null
        ? assignment.group_name ?? `Группа #${assignment.group_id}`
        : assignment.student_username ?? assignment.student_id ?? 'Ученик'
      return { value: String(assignment.id), label: `${target} · назначение #${assignment.id}` }
    })
    .sort((a, b) => a.label.localeCompare(b.label))
)
const draftGroupItems = computed(() => {
  const seen = new Map<string, string>()
  for (const assignment of draftModeAssignments.value) {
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
const draftAttemptRuleItems = computed(() => attemptRuleOptions(overviewDraft.modeFilter))
const draftAttemptRuleHint = computed(() => attemptRuleHint(overviewDraft.modeFilter))
const draftPageSizeOptions = computed(() =>
  safePageSizeOptions(
    analytics.value?.matrix.tasks.length ?? analytics.value?.tasks.length ?? 0,
    overviewDraft.pageSize
  )
)
const draftSelectedVariantItem = computed(() =>
  variantItems.value.find(item => item.value === overviewDraft.variantId)
)

watch(
  [() => overviewDraft.variantId, () => overviewDraft.modeFilter],
  () => {
    if (syncingDraft) {
      return
    }
    const next = pruneDependentVariantFilters(
      {
        selectedAssignmentId: overviewDraft.selectedAssignmentId,
        groupId: overviewDraft.groupId
      },
      draftAssignmentItems.value.map(item => item.value),
      draftGroupItems.value.map(item => item.value)
    )
    overviewDraft.selectedAssignmentId = next.selectedAssignmentId
    overviewDraft.groupId = next.groupId
  },
  { flush: 'sync' }
)

// Списки drawer «Динамики» от черновика.
const draftDynamicsSubjectAssignments = computed(() =>
  assignments.value.filter(assignment =>
    assignment.subject === dynamicsDraft.subject
    && assignmentMatchesMode(assignment.mode, dynamicsDraft.mode)
  )
)
const draftDynamicsVariantItems = computed(() => {
  const seen = new Map<string, { value: string, label: string }>()
  for (const assignment of draftDynamicsSubjectAssignments.value) {
    const key = String(assignment.test_template_id)
    if (!seen.has(key)) {
      seen.set(key, {
        value: key,
        label: assignment.variant_title ?? `Вариант #${assignment.test_template_id}`
      })
    }
  }
  return [...seen.values()].sort((a, b) => a.label.localeCompare(b.label))
})
const draftDynamicsAssignmentItems = computed(() =>
  draftDynamicsSubjectAssignments.value
    .filter(assignment =>
      !dynamicsDraft.variantId || String(assignment.test_template_id) === dynamicsDraft.variantId
    )
    .filter(assignment => dynamicsAssignmentTargetApplies(
      assignment,
      dynamicsDraft.scope,
      dynamicsDraft.groupId,
      dynamicsDraft.studentId
    ))
    .map((assignment) => {
      const target = assignment.group_id != null
        ? assignment.group_name ?? `Группа #${assignment.group_id}`
        : assignment.student_username ?? assignment.student_id ?? 'Ученик'
      return { value: String(assignment.id), label: `${target} · назначение #${assignment.id}` }
    })
    .sort((a, b) => a.label.localeCompare(b.label))
)
const draftDynamicsVariantSelectItems = computed(() => [
  { value: DYNAMICS_ALL_OPTION, label: 'Все варианты предмета' },
  ...draftDynamicsVariantItems.value
])
const draftDynamicsAssignmentSelectItems = computed(() => [
  { value: DYNAMICS_ALL_OPTION, label: 'Все назначения' },
  ...draftDynamicsAssignmentItems.value
])
const draftDynamicsAttemptRuleItems = computed(() => attemptRuleOptions(dynamicsDraft.mode))
const draftDynamicsAttemptRuleHint = computed(() => attemptRuleHint(dynamicsDraft.mode))

const draftDynamicsVariantIdModel = computed({
  get: () => dynamicsDraft.variantId || DYNAMICS_ALL_OPTION,
  set: (value: string | undefined) => {
    dynamicsDraft.variantId = !value || value === DYNAMICS_ALL_OPTION ? '' : value
  }
})
const draftDynamicsAssignmentIdModel = computed({
  get: () => dynamicsDraft.assignmentId || DYNAMICS_ALL_OPTION,
  set: (value: string | undefined) => {
    dynamicsDraft.assignmentId = !value || value === DYNAMICS_ALL_OPTION ? '' : value
  }
})

watch(() => dynamicsDraft.subject, () => {
  if (!syncingDraft) {
    dynamicsDraft.variantId = ''
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })
watch(() => dynamicsDraft.variantId, () => {
  if (!syncingDraft) {
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })
watch(() => dynamicsDraft.mode, () => {
  if (!syncingDraft) {
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })
watch(() => dynamicsDraft.scope, () => {
  if (!syncingDraft) {
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })
watch(() => dynamicsDraft.groupId, () => {
  if (!syncingDraft) {
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })
watch(() => dynamicsDraft.studentId, () => {
  if (!syncingDraft) {
    dynamicsDraft.assignmentId = ''
  }
}, { flush: 'sync' })

// --- Chips применённых фильтров: клик открывает drawer и чистит только черновик ---
interface FilterChip {
  id: string
  /** Название фильтра для aria-label «Изменить фильтр: …». */
  name: string
  label: string
  /** Очищает соответствующее поле черновика; применённый фильтр не меняется. */
  clearDraftFilter: () => void
}

/**
 * Клик по chip открывает drawer с очищенным черновиком фильтра.
 * При закрытом drawer черновик предварительно синхронизируется с применённым
 * срезом; при уже открытом drawer его остальные правки не сбрасываются.
 */
function openFiltersFromChip(chip: FilterChip) {
  if (!filterDrawerOpen.value) {
    copyAppliedToDrafts()
  }
  chip.clearDraftFilter()
  filterDrawerOpen.value = true
}

const overviewFilterChips = computed<FilterChip[]>(() => {
  const chips: FilterChip[] = []
  const defaultVariant = variantItems.value[0]?.value
  if (variantId.value && variantId.value !== defaultVariant) {
    const label = selectedVariantItem.value?.label ?? 'Вариант'
    chips.push({
      id: 'variant',
      name: 'Вариант',
      label: `Вариант: ${label}`,
      clearDraftFilter: () => {
        const next = variantItems.value[0]?.value
        overviewDraft.variantId = next
      }
    })
  }
  if (scopeMode.value === 'assignment' && selectedAssignmentId.value) {
    const label = assignmentItems.value.find(item => item.value === selectedAssignmentId.value)?.label
      ?? `Назначение #${selectedAssignmentId.value}`
    chips.push({
      id: 'assignment',
      name: 'Назначение',
      label,
      clearDraftFilter: () => {
        overviewDraft.selectedAssignmentId = ''
        overviewDraft.scopeMode = 'all'
      }
    })
  }
  if (scopeMode.value === 'group' && groupId.value !== '0') {
    const label = groupItems.value.find(item => item.value === groupId.value)?.label ?? 'Группа'
    chips.push({
      id: 'group',
      name: 'Группа',
      label: `Группа: ${label}`,
      clearDraftFilter: () => {
        overviewDraft.groupId = '0'
        overviewDraft.scopeMode = 'all'
      }
    })
  }
  if (scopeMode.value === 'students' && selectedStudentIds.value.length) {
    const names = selectedStudentIds.value
      .map(id => studentItems.value.find(item => item.value === id)?.label ?? id)
      .join(', ')
    chips.push({
      id: 'students',
      name: 'Ученики',
      label: `Ученики: ${names}`,
      clearDraftFilter: () => {
        overviewDraft.selectedStudentIds = []
        overviewDraft.scopeMode = 'all'
      }
    })
  }
  if (scopeMode.value === 'without_group') {
    chips.push({
      id: 'without_group',
      name: 'Область',
      label: 'Область: Без группы',
      clearDraftFilter: () => {
        overviewDraft.scopeMode = 'all'
      }
    })
  }
  if (attemptRule.value !== DEFAULT_ATTEMPT_RULE) {
    const label = attemptRuleOptions(modeFilter.value)
      .find(option => option.value === attemptRule.value)?.label ?? attemptRule.value
    chips.push({
      id: 'attemptRule',
      name: 'Правило попыток',
      label: `Правило попыток: ${label}`,
      clearDraftFilter: () => {
        overviewDraft.attemptRule = DEFAULT_ATTEMPT_RULE
      }
    })
  }
  if (bestByTask.value) {
    chips.push({
      id: 'bestByTask',
      name: 'Лучший результат по заданиям',
      label: 'Лучший результат по заданиям',
      clearDraftFilter: () => {
        overviewDraft.bestByTask = false
      }
    })
  }
  if (statusFilter.value !== 'all') {
    const label = STATUS_FILTER_OPTIONS.find(option => option.value === statusFilter.value)?.label
      ?? statusFilter.value
    chips.push({
      id: 'status',
      name: 'Статус',
      label: `Статус: ${label}`,
      clearDraftFilter: () => {
        overviewDraft.statusFilter = 'all'
      }
    })
  }
  if (modeFilter.value !== 'control') {
    const label = MODE_FILTER_OPTIONS.find(option => option.value === modeFilter.value)?.label
      ?? modeFilter.value
    chips.push({
      id: 'mode',
      name: 'Режим',
      label: `Режим: ${label}`,
      clearDraftFilter: () => {
        overviewDraft.modeFilter = 'control'
      }
    })
  }
  if (dateFrom.value || dateTo.value) {
    chips.push({
      id: 'period',
      name: 'Период',
      label: `Период: ${periodLabel(dateFrom.value, dateTo.value)}`,
      clearDraftFilter: () => {
        overviewDraft.dateFrom = ''
        overviewDraft.dateTo = ''
      }
    })
  }
  if (pageSize.value !== 50) {
    chips.push({
      id: 'pageSize',
      name: 'Строк на странице',
      label: `Строк на странице: ${pageSize.value}`,
      clearDraftFilter: () => {
        overviewDraft.pageSize = 50
      }
    })
  }
  return chips
})

const studentsFilterChips = computed<FilterChip[]>(() => {
  const chips: FilterChip[] = []
  if (studentGroupId.value !== '0') {
    const label = studentGroupItems.value.find(item => item.value === studentGroupId.value)?.label
      ?? 'Группа'
    chips.push({
      id: 'students-group',
      name: 'Группа',
      label: `Группа: ${label}`,
      clearDraftFilter: () => {
        studentsDraft.groupId = '0'
      }
    })
  }
  if (studentSubject.value !== 'all') {
    const label = studentSubjectItems.value.find(item => item.value === studentSubject.value)?.label
      ?? 'Предмет'
    chips.push({
      id: 'students-subject',
      name: 'Предмет',
      label: `Предмет: ${label}`,
      clearDraftFilter: () => {
        studentsDraft.subject = 'all'
      }
    })
  }
  if (studentsSearch.value.trim()) {
    chips.push({
      id: 'students-search',
      name: 'Поиск по ученику',
      label: `Поиск: ${studentsSearch.value.trim()}`,
      clearDraftFilter: () => {
        studentsDraft.search = ''
      }
    })
  }
  return chips
})

const dynamicsFilterChips = computed<FilterChip[]>(() => {
  const chips: FilterChip[] = []
  const applied = dynamicsFilters
  if (applied.subject && applied.subject !== defaultDynamicsSubject.value) {
    const label = subjectName(applied.subject, subjectCatalog.value)
    chips.push({
      id: 'dynamics-subject',
      name: 'Предмет',
      label: `Предмет: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.subject = defaultDynamicsSubject.value
      }
    })
  }
  if (applied.scope === 'student' && applied.studentId) {
    const label = studentCatalog.value.find(s => s.student_id === applied.studentId)?.username
      ?? 'Ученик'
    chips.push({
      id: 'dynamics-student',
      name: 'Ученик',
      label: `Ученик: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.studentId = ''
      }
    })
  }
  if (applied.scope === 'group' && applied.groupId !== '0') {
    const label = groups.value.find(g => String(g.id) === applied.groupId)?.name ?? 'Группа'
    chips.push({
      id: 'dynamics-group',
      name: 'Группа',
      label: `Группа: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.scope = 'student'
        dynamicsDraft.groupId = '0'
      }
    })
  }
  if (applied.variantId) {
    const label = assignments.value.find(a => String(a.test_template_id) === applied.variantId)?.variant_title
      ?? `Вариант #${applied.variantId}`
    chips.push({
      id: 'dynamics-variant',
      name: 'Вариант',
      label: `Вариант: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.variantId = ''
      }
    })
  }
  if (applied.assignmentId) {
    chips.push({
      id: 'dynamics-assignment',
      name: 'Назначение',
      label: `Назначение #${applied.assignmentId}`,
      clearDraftFilter: () => {
        dynamicsDraft.assignmentId = ''
      }
    })
  }
  if (applied.mode !== DEFAULT_DYNAMICS_MODE) {
    const label = MODE_FILTER_OPTIONS.find(option => option.value === applied.mode)?.label ?? applied.mode
    chips.push({
      id: 'dynamics-mode',
      name: 'Режим',
      label: `Режим: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.mode = DEFAULT_DYNAMICS_MODE
      }
    })
  }
  if (applied.attemptRule !== DEFAULT_DYNAMICS_ATTEMPT_RULE) {
    const label = attemptRuleOptions(applied.mode)
      .find(option => option.value === applied.attemptRule)?.label ?? applied.attemptRule
    chips.push({
      id: 'dynamics-attemptRule',
      name: 'Правило попыток',
      label: `Правило попыток: ${label}`,
      clearDraftFilter: () => {
        dynamicsDraft.attemptRule = DEFAULT_DYNAMICS_ATTEMPT_RULE
      }
    })
  }
  if (applied.scope === 'group' && applied.periodGranularity !== DEFAULT_DYNAMICS_GRANULARITY) {
    chips.push({
      id: 'dynamics-granularity',
      name: 'Гранулярность периодов',
      label: `Гранулярность: ${dynamicsGranularityLabel(applied.periodGranularity)}`,
      clearDraftFilter: () => {
        dynamicsDraft.periodGranularity = DEFAULT_DYNAMICS_GRANULARITY
      }
    })
  }
  if (applied.dateFrom || applied.dateTo) {
    chips.push({
      id: 'dynamics-period',
      name: 'Период',
      label: `Период: ${periodLabel(applied.dateFrom, applied.dateTo)}`,
      clearDraftFilter: () => {
        dynamicsDraft.dateFrom = ''
        dynamicsDraft.dateTo = ''
      }
    })
  }
  return chips
})

const activeFilterChips = computed<FilterChip[]>(() => {
  if (isVariantOverviewTab(activeTab.value)) {
    return overviewFilterChips.value
  }
  if (activeTab.value === 'students') {
    return studentsFilterChips.value
  }
  return dynamicsFilterChips.value
})

const filtersButtonLabel = computed(() =>
  activeFilterChips.value.length
    ? `Фильтры (${activeFilterChips.value.length})`
    : 'Фильтры'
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
        // Динамика: deep-link применяем один раз к применённым фильтрам
        // страницы, чтобы remount вкладки не перезаписывал ручные правки.
        if (!dynamicsInitialAssignmentApplied.value) {
          dynamicsInitialAssignmentApplied.value = true
          Object.assign(
            dynamicsFilters,
            dynamicsFiltersForAssignment(focusedAssignment, dynamicsFilters.subject)
          )
        }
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
    if (isVariantOverviewTab(activeTab.value) && variantId.value) {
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

const dynamicsComponentRef = ref<InstanceType<typeof AnalyticsDynamics> | null>(null)

async function refreshCurrentAnalytics() {
  if (isVariantOverviewTab(activeTab.value)) {
    if (!catalogLoaded.value || variantId.value == null || variantId.value === '') {
      await load()
      return
    }
    await loadAnalytics()
  } else if (activeTab.value === 'dynamics') {
    dynamicsComponentRef.value?.reload()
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

// Presentation-only сортировка вкладки «Ученики» (отдельные ключи на виджет).
type StudentsChartSortField = 'score' | 'username'
const studentsChartSort = useSortPreference<StudentsChartSortField>(
  'analytics:v1:students:chart',
  ['score', 'username'],
  { field: 'score', direction: 'desc' }
)
const STUDENTS_CHART_SORT_OPTIONS = [
  { label: 'По баллу', value: 'score:desc' },
  { label: 'По имени', value: 'username:asc' }
]
function setStudentsChartSort(value: string) {
  studentsChartSort.value = parseSortOption<StudentsChartSortField>(
    value,
    ['score', 'username'],
    { field: 'score', direction: 'desc' }
  )
}

type StudentsTableSortField = 'username' | 'average_score' | 'average_test_score'
const studentsTableSort = useSortPreference<StudentsTableSortField>(
  'analytics:v1:students:table',
  ['username', 'average_score', 'average_test_score'],
  { field: 'username', direction: 'asc' }
)
const STUDENTS_TABLE_SORT_OPTIONS = [
  { label: 'По имени ↑', value: 'username:asc' },
  { label: 'По имени ↓', value: 'username:desc' },
  { label: 'По баллу ↑', value: 'average_score:asc' },
  { label: 'По баллу ↓', value: 'average_score:desc' },
  { label: 'По проценту ↑', value: 'average_test_score:asc' },
  { label: 'По проценту ↓', value: 'average_test_score:desc' }
]
function setStudentsTableSort(value: string) {
  studentsTableSort.value = parseSortOption<StudentsTableSortField>(
    value,
    ['username', 'average_score', 'average_test_score'],
    { field: 'username', direction: 'asc' }
  )
}

const sortedFilteredStudents = computed(() =>
  sortByPreference(filteredStudents.value, studentsTableSort.value, {
    username: row => row.username,
    average_score: row => row.average_score,
    average_test_score: row => row.average_test_score
  })
)

/** Топ учеников по среднему первичному баллу (для горизонтальной диаграммы). */
const topStudents = computed(() => {
  const top = [...studentsWithAttempts.value]
    .filter(row => row.average_score != null)
    .sort((a, b) => (b.average_score ?? 0) - (a.average_score ?? 0))
    .slice(0, 12)
  return studentsChartSort.value.field === 'username'
    ? sortByPreference(top, studentsChartSort.value, {
        score: row => row.average_score,
        username: row => row.username
      })
    : top
})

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
    <div class="space-y-3">
      <h1 class="text-xl font-semibold text-highlighted">
        Аналитика
      </h1>
      <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <UTabs
          :model-value="activeTab"
          :items="analyticsTabItems"
          :content="false"
          color="primary"
          variant="pill"
          class="max-w-full overflow-x-auto"
          @update:model-value="value => activeTab = value as AnalyticsTab"
        />
        <div class="flex flex-wrap items-center gap-2">
          <UButton
            id="analytics-filters-button"
            :label="filtersButtonLabel"
            icon="i-lucide-list-filter"
            color="neutral"
            variant="outline"
            aria-haspopup="dialog"
            @click="openFilters"
          />
          <UButton
            label="Обновить"
            icon="i-lucide-refresh-cw"
            color="neutral"
            variant="outline"
            :loading="isVariantOverviewTab(activeTab) ? (catalogLoading || loading) : activeTab === 'students' ? studentsLoading : false"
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
          <UPopover v-if="isVariantOverviewTab(activeTab)">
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
        v-if="activeFilterChips.length"
        class="flex flex-wrap items-center gap-1.5"
        aria-label="Активные фильтры"
      >
        <UTooltip
          v-for="chip in activeFilterChips"
          :key="chip.id"
          :text="chip.label"
        >
          <UBadge
            color="neutral"
            variant="subtle"
            class="max-w-60"
          >
            <span class="truncate">{{ chip.label }}</span>
            <UButton
              icon="i-lucide-x"
              size="xs"
              color="neutral"
              variant="link"
              :aria-label="`Изменить фильтр: ${chip.name}`"
              @click="openFiltersFromChip(chip)"
            />
          </UBadge>
        </UTooltip>
      </div>
    </div>

    <UDrawer
      v-model:open="filterDrawerOpen"
      title="Фильтры"
      close
      :direction="isMobileDrawer ? 'bottom' : 'right'"
      :ui="{
        content: 'sm:max-w-md max-h-[96dvh] overflow-hidden',
        container: 'flex-1 min-h-0 overflow-hidden',
        body: 'min-h-0 overflow-y-auto',
        footer: 'shrink-0'
      }"
      @update:open="value => { if (!value) focusFiltersButton() }"
    >
      <template #body>
        <div class="space-y-3">
          <div
            v-if="isVariantOverviewTab(activeTab)"
            class="space-y-3"
          >
            <UFormField
              label="Вариант"
              class="w-full"
            >
              <USelectMenu
                v-model="overviewDraft.variantId"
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
                    :class="variantDotClass(draftSelectedVariantItem)"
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
                v-model="overviewDraft.scopeMode"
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
              v-if="overviewDraft.scopeMode === 'assignment'"
              label="Назначение"
              class="w-full"
            >
              <USelectMenu
                v-model="overviewDraft.selectedAssignmentId"
                :items="draftAssignmentItems"
                value-key="value"
                placeholder="Выберите назначение"
                icon="i-lucide-clipboard-list"
                :search-input="{ placeholder: 'Группа, ученик или номер…', variant: 'none' }"
                :disabled="!draftAssignmentItems.length"
                class="w-full"
              />
            </UFormField>

            <UFormField
              v-if="overviewDraft.scopeMode === 'group'"
              label="Группа"
              class="w-full"
            >
              <USelectMenu
                v-model="overviewDraft.groupId"
                :items="draftGroupItems"
                value-key="value"
                placeholder="Поиск группы…"
                icon="i-lucide-users"
                :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
                :disabled="!draftGroupItems.length || draftGroupItems.length <= 1"
                class="w-full"
              />
            </UFormField>

            <UFormField
              v-if="overviewDraft.scopeMode === 'students'"
              label="Ученики"
              class="w-full"
            >
              <USelectMenu
                v-model="overviewDraft.selectedStudentIds"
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
                v-model="overviewDraft.attemptRule"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Правило выбора попытки"
                :disabled="overviewDraft.bestByTask"
              >
                <option
                  v-for="option in draftAttemptRuleItems"
                  :key="option.value"
                  :value="option.value"
                >
                  {{ option.label }}
                </option>
              </select>
              <p
                v-if="draftAttemptRuleHint"
                class="mt-1 text-xs text-muted"
              >
                {{ draftAttemptRuleHint }}
              </p>
            </UFormField>

            <label class="flex max-w-xs items-start gap-2 text-sm text-default">
              <input
                v-model="overviewDraft.bestByTask"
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
                v-model="overviewDraft.statusFilter"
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
                v-model="overviewDraft.modeFilter"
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
                v-model="overviewDraft.dateFrom"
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
                v-model="overviewDraft.dateTo"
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
                v-model.number="overviewDraft.pageSize"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Размер страницы"
              >
                <option
                  v-for="size in draftPageSizeOptions"
                  :key="size"
                  :value="size"
                >
                  {{ size }}
                </option>
              </select>
            </UFormField>
          </div>

          <div
            v-else-if="activeTab === 'students'"
            class="space-y-3"
          >
            <UFormField
              label="Группа"
              class="w-full"
            >
              <USelectMenu
                v-model="studentsDraft.groupId"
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
                v-model="studentsDraft.subject"
                :items="studentSubjectItems"
                value-key="value"
                placeholder="Все предметы"
                icon="i-lucide-book-open"
                class="w-full"
              />
            </UFormField>
            <UFormField
              label="Поиск по ученику"
              class="w-full"
            >
              <UInput
                v-model="studentsDraft.search"
                placeholder="Поиск по ученику"
                icon="i-lucide-search"
                aria-label="Поиск по ученику"
                class="w-full"
              />
            </UFormField>
          </div>

          <div
            v-else
            class="space-y-3"
          >
            <div class="flex flex-wrap items-center gap-2">
              <span class="text-xs font-semibold uppercase tracking-wide text-muted">Область</span>
              <div class="inline-flex rounded-lg border border-default p-0.5">
                <UButton
                  v-for="option in DYNAMICS_SCOPE_OPTIONS"
                  :key="option.value"
                  :label="option.label"
                  size="xs"
                  :color="dynamicsDraft.scope === option.value ? 'primary' : 'neutral'"
                  :variant="dynamicsDraft.scope === option.value ? 'soft' : 'ghost'"
                  :aria-pressed="dynamicsDraft.scope === option.value"
                  @click="dynamicsDraft.scope = option.value"
                />
              </div>
            </div>

            <UFormField
              label="Предмет"
              class="w-full"
            >
              <select
                v-model="dynamicsDraft.subject"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Предмет динамики"
              >
                <option value="">
                  Выберите предмет
                </option>
                <option
                  v-for="item in subjectCatalog.map(subject => ({ value: subject.code, label: subject.name }))"
                  :key="item.value"
                  :value="item.value"
                >
                  {{ item.label }}
                </option>
              </select>
            </UFormField>

            <UFormField
              v-if="dynamicsDraft.scope === 'student'"
              label="Ученик"
              class="w-full"
            >
              <USelectMenu
                v-model="dynamicsDraft.studentId"
                :items="studentItems"
                value-key="value"
                placeholder="Выберите ученика"
                icon="i-lucide-user"
                :search-input="{ placeholder: 'Логин ученика…', variant: 'none' }"
                :disabled="!studentItems.length"
                class="w-full"
              />
            </UFormField>

            <UFormField
              v-else
              label="Группа"
              class="w-full"
            >
              <USelectMenu
                v-model="dynamicsDraft.groupId"
                :items="[{ value: '0', label: 'Выберите группу' }, ...groups.map(group => ({ value: String(group.id), label: group.name }))]"
                value-key="value"
                placeholder="Выберите группу"
                icon="i-lucide-users"
                :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
                :disabled="!groups.length"
                class="w-full"
              />
            </UFormField>

            <UFormField
              label="Вариант (опционально)"
              class="w-full"
            >
              <USelectMenu
                v-model="draftDynamicsVariantIdModel"
                :items="draftDynamicsVariantSelectItems"
                value-key="value"
                placeholder="Все варианты предмета"
                icon="i-lucide-file-text"
                :search-input="{ placeholder: 'Название варианта…', variant: 'none' }"
                :disabled="!draftDynamicsVariantItems.length"
                class="w-full"
              />
            </UFormField>

            <UFormField
              label="Назначение (опционально)"
              class="w-full"
            >
              <USelectMenu
                v-model="draftDynamicsAssignmentIdModel"
                :items="draftDynamicsAssignmentSelectItems"
                value-key="value"
                placeholder="Все назначения"
                icon="i-lucide-clipboard-list"
                :search-input="{ placeholder: 'Группа, ученик или номер…', variant: 'none' }"
                :disabled="!draftDynamicsAssignmentItems.length"
                class="w-full"
              />
            </UFormField>

            <UFormField
              label="Режим"
              class="w-full"
            >
              <select
                v-model="dynamicsDraft.mode"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Режим попыток"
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
              label="Правило попыток"
              class="w-full"
            >
              <select
                v-model="dynamicsDraft.attemptRule"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Правило выбора попыток"
              >
                <option
                  v-for="option in draftDynamicsAttemptRuleItems"
                  :key="option.value"
                  :value="option.value"
                >
                  {{ option.label }}
                </option>
              </select>
              <p
                v-if="draftDynamicsAttemptRuleHint"
                class="mt-1 text-xs text-muted"
              >
                {{ draftDynamicsAttemptRuleHint }}
              </p>
            </UFormField>

            <UFormField
              v-if="dynamicsDraft.scope === 'group'"
              label="Гранулярность периодов"
              class="w-full"
            >
              <select
                v-model="dynamicsDraft.periodGranularity"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Гранулярность периодов группы"
              >
                <option
                  v-for="option in DYNAMICS_GRANULARITY_OPTIONS"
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
                v-model="dynamicsDraft.dateFrom"
                type="date"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Дата начала периода"
              >
            </UFormField>

            <UFormField
              label="Период по"
              class="w-full"
            >
              <input
                v-model="dynamicsDraft.dateTo"
                type="date"
                class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
                aria-label="Дата окончания периода"
              >
            </UFormField>
          </div>
        </div>
      </template>
      <template #footer>
        <div class="flex flex-wrap items-center justify-end gap-2">
          <UButton
            label="Сбросить"
            icon="i-lucide-rotate-ccw"
            color="neutral"
            variant="ghost"
            @click="resetDraftToDefaults"
          />
          <UButton
            label="Отмена"
            color="neutral"
            variant="outline"
            @click="closeFiltersDrawer"
          />
          <UButton
            label="Применить"
            color="primary"
            @click="applyDraftFilters"
          />
        </div>
      </template>
    </UDrawer>

    <UAlert
      v-if="errorMessage && isVariantOverviewTab(activeTab)"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: retryCurrentError }]"
    />

    <UAlert
      v-if="refreshErrorMessage && isVariantOverviewTab(activeTab)"
      color="warning"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      role="status"
      title="Не удалось обновить аналитику"
      :description="`Показаны последние загруженные данные. ${refreshErrorMessage}`"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'warning', variant: 'outline', onClick: () => loadAnalytics() }]"
    />

    <div
      v-if="isVariantOverviewTab(activeTab) && (catalogLoading || loading)"
      class="flex items-center justify-center gap-2 py-16"
      role="status"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
      <span class="text-sm text-muted">Загрузка аналитики</span>
    </div>

    <template v-else-if="!errorMessage && isVariantOverviewTab(activeTab) && !assignments.length">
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

    <template v-else-if="!errorMessage && isVariantOverviewTab(activeTab) && analytics">
      <VariantOverview
        :overview="analytics"
        :view="activeTab === 'tasks' ? 'tasks' : 'overview'"
        :show-criteria-action="hasCriteriaData"
        @open-attempt="openAttemptReview"
        @open-review="openReviewQueue"
        @open-criteria="openStudentCriteria"
        @open-student="openStudentCard"
        @update:page="onOverviewPageChange"
      />

      <UCard v-if="activeTab === 'overview' && criteriaScopeKey && (criteriaLoading || hasCriteriaData)">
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
        ref="dynamicsComponentRef"
        :subjects="subjectCatalog"
        :groups="groups"
        :assignments="assignments"
        :students="studentCatalog"
        :filters="dynamicsFilters"
        :show-filters="false"
        :initial-assignment-id="dynamicsInitialAssignmentId"
        :initial-assignment-applied="dynamicsInitialAssignmentApplied"
        @initial-assignment-applied="dynamicsInitialAssignmentApplied = true"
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
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ studentsWithStatEligible.length }}
          </p>
          <p class="text-sm text-muted">
            Учитывается в статистике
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
          </div>

          <div class="grid gap-4 lg:grid-cols-2">
            <AnalyticsChartCard
              v-if="topStudents.length"
              title="Средний балл учеников"
              subtitle="Топ-12 по среднему первичному баллу."
              icon="i-lucide-chart-no-axes-column-increasing"
            >
              <template #actions>
                <AnalyticsSortControl
                  :model-value="sortOptionValue(studentsChartSort)"
                  :options="STUDENTS_CHART_SORT_OPTIONS"
                  aria-label="Сортировка среднего балла учеников"
                  @update:model-value="setStudentsChartSort"
                />
              </template>
              <AnalyticsBarChart
                :data="topStudentsData"
                :options="barChartOptions({ horizontal: true, showLegend: false, integerTicks: false })"
                :height="topStudentsChartHeight"
              />
            </AnalyticsChartCard>

            <AnalyticsChartCard
              v-if="studentsData?.students.length"
              title="Кто уже приступил"
              subtitle="Доля учеников с хотя бы одной попыткой."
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
              </div>
              <div class="flex flex-wrap items-center gap-2">
                <AnalyticsSortControl
                  :model-value="sortOptionValue(studentsTableSort)"
                  :options="STUDENTS_TABLE_SORT_OPTIONS"
                  aria-label="Сортировка таблицы учеников"
                  @update:model-value="setStudentsTableSort"
                />
                <UBadge
                  :label="`Показано: ${filteredStudents.length}`"
                  color="neutral"
                  variant="subtle"
                  icon="i-lucide-users"
                />
              </div>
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
                  v-for="row in sortedFilteredStudents"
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

        <UCollapsible>
          <UButton
            label="Как рассчитаны показатели"
            icon="i-lucide-info"
            color="neutral"
            variant="ghost"
            trailing-icon="i-lucide-chevron-down"
            aria-label="Как рассчитаны показатели вкладки учеников"
          />
          <template #content>
            <div class="space-y-2 rounded-xl border border-default p-4 text-sm text-muted">
              <p>
                «Приступали» — ученики с любой попыткой, включая незавершённые. В статистику входят завершённые попытки,
                а в режиме тренажёра также черновики; незавершённые проверочные не входят.
              </p>
              <p>
                Средние баллы считаются по попыткам, учитываемым в статистике. Диаграмма показывает топ-12 по среднему первичному баллу.
              </p>
            </div>
          </template>
        </UCollapsible>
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
          show-full-simulation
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
