import { computed, reactive, ref, watch } from 'vue'
import type { DynamicsParams, DynamicsResponse } from '~/types/api'
import { apiErrorMessage } from '~/composables/useApi'
import {
  buildDynamicsParams,
  defaultDynamicsFilters,
  type DynamicsFilterState
} from '~/utils/analyticsDynamics'

export interface DynamicsApiLike {
  dynamics: (params: DynamicsParams) => Promise<DynamicsResponse>
}

/**
 * Состояние и загрузка вкладки «Динамика» (ТЗ №3, этап 2).
 *
 * Валидация фильтров вынесена в `buildDynamicsParams`: обязательные поля дают
 * подсказку (`hintMessage`), а не ошибку запроса, а несовместимые значения —
 * понятную ошибку. Устаревшие ответы отбрасываются по номеру запроса.
 */
export function useAnalyticsDynamics(options: {
  api: DynamicsApiLike
  /** Вкладка активна: запрос уходит только когда блок действительно показан. */
  enabled?: () => boolean
  /**
   * Внешнее применённое состояние фильтров (страница аналитики держит его
   * для drawer/chips): composable работает с тем же reactive-объектом.
   */
  filters?: DynamicsFilterState
}) {
  const filters = options.filters
    ? reactive(options.filters)
    : reactive<DynamicsFilterState>(defaultDynamicsFilters())
  const data = ref<DynamicsResponse | null>(null)
  const loading = ref(false)
  const errorMessage = ref('')
  // Ошибка фонового обновления: не скрывает последний удачный срез.
  const refreshErrorMessage = ref('')
  // Не выбран обязательный фильтр: подсказка вместо запроса.
  const hintMessage = ref('')

  let requestSeq = 0

  const filterKey = computed(() => JSON.stringify({
    scope: filters.scope,
    subject: filters.subject,
    studentId: filters.studentId,
    groupId: filters.groupId,
    variantId: filters.variantId,
    assignmentId: filters.assignmentId,
    mode: filters.mode,
    attemptRule: filters.attemptRule,
    dateFrom: filters.dateFrom,
    dateTo: filters.dateTo,
    periodGranularity: filters.scope === 'group' ? filters.periodGranularity : null
  }))

  async function load(silent = false) {
    if (options.enabled && !options.enabled()) {
      return
    }
    const built = buildDynamicsParams({ ...filters })
    if (built.kind === 'hint') {
      requestSeq += 1
      data.value = null
      hintMessage.value = built.hint
      errorMessage.value = ''
      refreshErrorMessage.value = ''
      loading.value = false
      return
    }
    if (built.kind === 'error') {
      requestSeq += 1
      data.value = null
      hintMessage.value = ''
      errorMessage.value = built.error
      refreshErrorMessage.value = ''
      loading.value = false
      return
    }
    const requestId = ++requestSeq
    if (!silent) {
      loading.value = true
      errorMessage.value = ''
      refreshErrorMessage.value = ''
      hintMessage.value = ''
    }
    try {
      const result = await options.api.dynamics(built.params)
      if (requestId === requestSeq) {
        data.value = result
        errorMessage.value = ''
        refreshErrorMessage.value = ''
        hintMessage.value = ''
      }
    } catch (err) {
      if (requestId === requestSeq) {
        const message = apiErrorMessage(err, 'Не удалось загрузить динамику')
        if (silent && data.value != null) {
          refreshErrorMessage.value = message
        } else {
          errorMessage.value = message
          refreshErrorMessage.value = ''
          data.value = null
        }
      }
    } finally {
      if (requestId === requestSeq) {
        loading.value = false
      }
    }
  }

  async function retry() {
    await load()
  }

  function resetFilters(overrides: Partial<DynamicsFilterState> = {}) {
    Object.assign(filters, defaultDynamicsFilters(), overrides)
  }

  // Любая смена фильтров перечитывает срез; страницу/лимиты динамика не листает.
  // immediate: при remount с уже заполненными фильтрами данные загружаются сразу.
  watch(filterKey, () => {
    void load()
  }, { immediate: true })

  return {
    filters,
    data,
    loading,
    errorMessage,
    refreshErrorMessage,
    hintMessage,
    filterKey,
    load,
    retry,
    resetFilters
  }
}
