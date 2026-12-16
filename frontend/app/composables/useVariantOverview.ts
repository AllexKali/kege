import { computed, ref, watch, type Ref } from 'vue'
import type {
  AnalyticsModeFilter,
  AnalyticsOverviewScope,
  AnalyticsStatusFilter,
  AttemptRule,
  VariantOverviewParams,
  VariantOverviewResponse
} from '~/types/api'
import { apiErrorMessage } from '~/composables/useApi'
import {
  DEFAULT_ATTEMPT_RULE,
  buildVariantOverviewParams,
  defaultOverviewFilters,
  isMatrixTooLargeError,
  isVariantOverviewTab,
  nextPageSizeAfterMatrixError,
  type AnalyticsTab,
  type VariantOverviewFilterState
} from '~/utils/analyticsOverview'

export interface VariantOverviewApiLike {
  variantOverview: (testTemplateId: number, params?: VariantOverviewParams) => Promise<VariantOverviewResponse>
}

/**
 * Состояние и загрузка основного среза разбора варианта.
 *
 * Вынесено из страницы, чтобы покрыть тестами legacy-вкладку `?tab=students`,
 * повторную загрузку, сброс зависимых фильтров и валидацию области.
 */
export function useVariantOverview(options: {
  analyticsApi: VariantOverviewApiLike
  activeTab: Ref<AnalyticsTab>
  /** Синхронно сбрасывает зависимые назначение/группу при смене variantId/modeFilter. */
  pruneDependentFilters?: () => void
}) {
  const variantId = ref<string | undefined>(undefined)
  const scopeMode = ref<AnalyticsOverviewScope>('all')
  const selectedAssignmentId = ref('')
  const groupId = ref('0')
  const selectedStudentIds = ref<string[]>([])
  const attemptRule = ref<AttemptRule>(DEFAULT_ATTEMPT_RULE)
  const bestByTask = ref(false)
  const statusFilter = ref<AnalyticsStatusFilter>('all')
  const modeFilter = ref<AnalyticsModeFilter>('control')
  const dateFrom = ref('')
  const dateTo = ref('')
  const page = ref(1)
  const pageSize = ref(50)
  const analytics = ref<VariantOverviewResponse | null>(null)
  const loading = ref(false)
  const errorMessage = ref('')
  // Ошибка фонового (silent) обновления: не скрывает последний удачный срез.
  const refreshErrorMessage = ref('')
  // Счётчик запросов: ответы устаревших запросов игнорируются (гонка при смене фильтров).
  let analyticsRequest = 0
  let skipNextPageLoad = false

  function filterState(): VariantOverviewFilterState {
    return {
      variantId: variantId.value,
      scopeMode: scopeMode.value,
      selectedAssignmentId: selectedAssignmentId.value,
      groupId: groupId.value,
      selectedStudentIds: selectedStudentIds.value,
      attemptRule: attemptRule.value,
      bestByTask: bestByTask.value,
      statusFilter: statusFilter.value,
      modeFilter: modeFilter.value,
      dateFrom: dateFrom.value,
      dateTo: dateTo.value,
      page: page.value,
      pageSize: pageSize.value
    }
  }

  async function loadAnalytics(silent = false) {
    if (variantId.value == null || variantId.value === '') {
      analyticsRequest += 1
      analytics.value = null
      loading.value = false
      errorMessage.value = ''
      refreshErrorMessage.value = ''
      return
    }
    const built = buildVariantOverviewParams(filterState())
    if (built.error) {
      analyticsRequest += 1
      analytics.value = null
      errorMessage.value = built.error
      refreshErrorMessage.value = ''
      loading.value = false
      return
    }
    const requestId = ++analyticsRequest
    if (!silent) {
      loading.value = true
      errorMessage.value = ''
      refreshErrorMessage.value = ''
    }
    try {
      const result = await options.analyticsApi.variantOverview(
        Number(variantId.value),
        built.params
      )
      if (requestId === analyticsRequest) {
        analytics.value = result
        errorMessage.value = ''
        refreshErrorMessage.value = ''
        // После уменьшения числа строк (например, silent refresh) текущая
        // страница может оказаться за пределами результата. Возвращаем её в
        // последнюю доступную: watcher на page перезагрузит актуальный срез.
        const rawTotalPages = Number(result.pagination?.total_pages)
        const maxPage = Number.isFinite(rawTotalPages) && rawTotalPages > 1
          ? Math.floor(rawTotalPages)
          : 1
        if (page.value > maxPage) {
          page.value = maxPage
        }
      }
    } catch (err) {
      // Не перетираем актуальный срез ответом устаревшего запроса.
      if (requestId === analyticsRequest) {
        if (isMatrixTooLargeError(err) && isVariantOverviewTab(options.activeTab.value)) {
          const nextPageSize = nextPageSizeAfterMatrixError(pageSize.value)
          if (nextPageSize != null) {
            // Консервативный fallback: watch на overviewFilterKey перезапросит
            // срез с меньшим page_size (страницу на 1 сбросит он же).
            pageSize.value = nextPageSize
            return
          }
        }
        const message = apiErrorMessage(err, 'Не удалось загрузить аналитику')
        if (silent && analytics.value != null) {
          // Фоновое обновление не должно терять последние удачные данные.
          refreshErrorMessage.value = message
        } else {
          errorMessage.value = message
          analytics.value = null
          refreshErrorMessage.value = ''
        }
      }
    } finally {
      if (requestId === analyticsRequest) {
        loading.value = false
      }
    }
  }

  /** Повторная загрузка среза после ошибки (кнопка «Повторить»). */
  async function retry() {
    await loadAnalytics()
  }

  function resetOverviewFilters() {
    const defaults = defaultOverviewFilters()
    scopeMode.value = defaults.scopeMode
    selectedAssignmentId.value = defaults.selectedAssignmentId
    groupId.value = defaults.groupId
    selectedStudentIds.value = defaults.selectedStudentIds
    attemptRule.value = defaults.attemptRule
    bestByTask.value = defaults.bestByTask
    statusFilter.value = defaults.statusFilter
    modeFilter.value = defaults.modeFilter
    dateFrom.value = defaults.dateFrom
    dateTo.value = defaults.dateTo
    page.value = defaults.page
    pageSize.value = defaults.pageSize
  }

  function onOverviewPageChange(nextPage: number) {
    if (nextPage >= 1 && nextPage !== page.value) {
      page.value = nextPage
    }
  }

  function onOverviewPageSizeChange(nextSize: number) {
    if (nextSize > 0 && nextSize !== pageSize.value) {
      pageSize.value = nextSize
    }
  }

  // Синхронный prune: зависимые назначение/группа сбрасываются до того, как
  // watch на overviewFilterKey батчем запустит запрос с устаревшими id.
  if (options.pruneDependentFilters) {
    watch([variantId, modeFilter], () => {
      options.pruneDependentFilters?.()
    }, { flush: 'sync' })
  }

  const overviewFilterKey = computed(() => JSON.stringify({
    variant: variantId.value,
    scope: scopeMode.value,
    assignment: selectedAssignmentId.value,
    group: groupId.value,
    students: selectedStudentIds.value,
    attemptRule: attemptRule.value,
    bestByTask: bestByTask.value,
    status: statusFilter.value,
    mode: modeFilter.value,
    dateFrom: dateFrom.value,
    dateTo: dateTo.value,
    pageSize: pageSize.value
  }))

  watch(overviewFilterKey, () => {
    if (!isVariantOverviewTab(options.activeTab.value)) {
      return
    }
    if (page.value !== 1) {
      skipNextPageLoad = true
      page.value = 1
    }
    void loadAnalytics()
  })

  watch(page, () => {
    if (!isVariantOverviewTab(options.activeTab.value)) {
      return
    }
    if (skipNextPageLoad) {
      skipNextPageLoad = false
      return
    }
    void loadAnalytics()
  })

  // Возврат на вкладки «Обзор»/«Задания» всегда перечитывает срез варианта:
  // изменения фильтров/fetch других вкладок не должны оставлять пустой экран.
  watch(options.activeTab, (tab) => {
    if (isVariantOverviewTab(tab) && variantId.value != null && variantId.value !== '') {
      void loadAnalytics()
    }
  })

  return {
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
    page,
    pageSize,
    analytics,
    loading,
    errorMessage,
    refreshErrorMessage,
    loadAnalytics,
    retry,
    resetOverviewFilters,
    onOverviewPageChange,
    onOverviewPageSizeChange
  }
}
