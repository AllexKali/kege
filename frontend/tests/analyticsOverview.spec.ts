import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { flushPromises, mount } from '@vue/test-utils'
import { nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import VariantOverview from '../app/components/analytics/VariantOverview.vue'
import { useVariantOverview } from '../app/composables/useVariantOverview'
import type { VariantOverviewParams, VariantOverviewResponse } from '../app/types/api'
import {
  BEST_BY_TASK_LABEL,
  assignmentMatchesMode,
  attemptRuleHint,
  attemptRuleLabel,
  attemptRuleOptions,
  buildVariantOverviewParams,
  cellDisplayStatus,
  cellStatusLabel,
  clampPageSizeToOptions,
  defaultOverviewFilters,
  displayFunnel,
  isMatrixTooLargeError,
  newerUnfinishedAttemptKind,
  newerUnfinishedAttemptNotice,
  nextPageSizeAfterMatrixError,
  overviewModeLabel,
  pruneDependentVariantFilters,
  resolveAnalyticsTab,
  resolveCellAttemptId,
  safePageSizeOptions,
  sortTasksByDifficulty,
  statEligibleIncludesTrainerDrafts,
  statEligibleModeLabel,
  studentActivitySummary,
  variantOverviewQuery,
  type AnalyticsTab
} from '../app/utils/analyticsOverview'

const stubs = {
  UCard: { template: '<div class="u-card"><slot name="header" /><slot /></div>' },
  UCollapsible: { template: '<div class="u-collapsible"><slot /><slot name="content" /></div>' },
  AnalyticsSortControl: { props: ['modelValue', 'options'], template: '<select class="sort-control" />' },
  UButton: {
    props: ['label', 'disabled', 'to'],
    template: '<button :disabled="disabled" :data-to="to && typeof to === \'object\' ? to.path : to">{{ label }}<slot /></button>'
  },
  UBadge: { props: ['label'], template: '<span class="u-badge">{{ label }}</span>' },
  UAlert: {
    props: ['title', 'description'],
    template: '<div class="u-alert">{{ title }} {{ description }}</div>'
  },
  UIcon: { template: '<i />' },
  AnalyticsChartCard: {
    props: ['title', 'subtitle'],
    template: '<div class="chart-card"><h3>{{ title }}</h3><p>{{ subtitle }}</p><slot /><slot name="actions" /></div>'
  },
  AnalyticsBarChart: { props: ['data', 'options', 'height'], template: '<div class="chart-stub" />' }
}

function makeOverview(overrides: Partial<VariantOverviewResponse> = {}): VariantOverviewResponse {
  const base: VariantOverviewResponse = {
    context: {
      test_template_id: 10,
      variant_title: 'Вариант 1',
      subject: 'informatics',
      assignment_id: null,
      group_id: null,
      without_group: false,
      student_ids: [],
      status: 'all',
      mode: 'control',
      date_from: null,
      date_to: null
    },
    attempt_rule: 'last_finished',
    best_by_task: false,
    denominator: {
      assignments_count: 1,
      students_count: 1,
      attempts_count: 1,
      period_attempts_count: 1,
      selected_attempts_count: 1,
      attempts_all_time_count: 1,
      finished_attempts_count: 1,
      draft_attempts_count: 0,
      live_attempts_count: 0,
      stat_eligible_attempts_count: 1,
      finished_count: 1,
      draft_count: 0,
      live_count: 0,
      stat_eligible_count: 1,
      rows_count: 1,
      metrics_rows_count: 1
    },
    funnel: {
      assigned: { count: 1, total: 1 },
      started: { count: 1, total: 1 },
      in_progress: { count: 0, total: 1 },
      finished: { count: 1, total: 1 },
      trainer_drafts: { count: 0, total: 1 },
      live: { count: 0, total: 1 },
      stat_eligible: { count: 1, total: 1 },
      pending_review: { count: 0, total: 1 },
      reviewed: { count: 1, total: 1 }
    },
    tasks: [{
      order: 1,
      number: 1,
      max_points: 1,
      correct_answer: '42',
      earned_points: 1,
      max_points_total: 1,
      raw_score_percent: 100,
      correct_count: 1,
      partial_count: 0,
      incorrect_count: 0,
      no_answer_count: 0,
      pending_count: 0,
      mastery_percent: 50
    }],
    matrix: {
      students: [{
        row_key: 'student-1:assignment-1',
        student_id: 'student-1',
        username: 'ivan',
        group_id: 1,
        group_name: 'Группа 1',
        assignment_group_id: 1,
        assignment_id: 1,
        attempt_id: 'attempt-1',
        latest_attempt_mode: 'exam',
        latest_is_finished: true,
        latest_is_draft: false,
        latest_is_live_only: false,
        latest_stat_eligible: true,
        status: 'finished',
        result_status: 'finished',
        live_status: 'finished',
        is_finished: true,
        stat_eligible: true,
        is_draft: false,
        is_live_only: false,
        attempts_count: 1,
        period_attempts_count: 1,
        selected_attempts_count: 1,
        finished_attempts_count: 1,
        draft_attempts_count: 0,
        live_attempts_count: 0,
        stat_eligible_attempts_count: 1
      }],
      tasks: [{ order: 1, number: 1, max_points: 1, correct_answer: '42' }],
      cells: {
        'student-1:assignment-1': {
          1: {
            status: 'correct',
            points: 1,
            max_points: 1,
            attempt_id: 'attempt-1',
            answered_at: '2026-01-01T10:00:00',
            answer: '42'
          }
        }
      }
    },
    distribution: {
      primary: [{ bucket: '1', count: 1, total: 1 }],
      test: [{ bucket: '50', count: 1, total: 1 }],
      total_finished: 1
    },
    students: [{
      row_key: 'student-1:assignment-1',
      student_id: 'student-1',
      username: 'ivan',
      group_id: 1,
      group_name: 'Группа 1',
      assignment_id: 1,
      assignment_group_id: 1,
      attempt_id: 'attempt-1',
      live_attempt_id: 'attempt-1',
      latest_attempt_mode: 'exam',
      latest_is_finished: true,
      latest_is_draft: false,
      latest_is_live_only: false,
      latest_stat_eligible: true,
      attempts_count: 1,
      period_attempts_count: 1,
      selected_attempts_count: 1,
      all_time_attempts_count: 2,
      finished_attempts_count: 1,
      draft_attempts_count: 0,
      live_attempts_count: 0,
      stat_eligible_attempts_count: 1,
      finished_count: 1,
      draft_count: 0,
      live_count: 0,
      stat_eligible_count: 1,
      stat_eligible: true,
      is_draft: false,
      is_live_only: false,
      is_finished: true,
      score: 1,
      max_score: 2,
      graded_max_score: 2,
      raw_score_percent: 50,
      test_score: 50,
      execution_time_minutes: 45,
      status: 'finished',
      result_status: 'finished',
      live_status: 'finished',
      pending_count: 0,
      started_at: '2026-01-01T09:15:00',
      finished_at: '2026-01-01T10:00:00'
    }],
    pagination: { page: 1, page_size: 50, total_rows: 1, total_pages: 1 },
    test_template_id: 10,
    variant_title: 'Вариант 1',
    subject: 'informatics',
    group_id: null,
    mode: 'exam',
    max_score: 2,
    assigned_count: 1,
    submissions_count: 1,
    submissions: []
  }
  return { ...base, ...overrides }
}

function mountOverview(overview: VariantOverviewResponse) {
  return mount(VariantOverview, {
    props: { overview },
    global: { stubs }
  })
}

describe('variantOverviewQuery', () => {
  it('сериализует все фильтры и пагинацию в snake_case', () => {
    const query = variantOverviewQuery({
      assignmentId: 7,
      groupId: 3,
      withoutGroup: true,
      studentIds: [' aaa ', 'bbb', ''],
      attemptRule: 'first_finished',
      bestByTask: true,
      status: 'pending_review',
      mode: 'trainer',
      dateFrom: '2026-01-01',
      dateTo: '2026-01-31',
      page: 2,
      pageSize: 25
    })

    expect(query).toEqual({
      assignment_id: 7,
      group_id: 3,
      without_group: true,
      student_ids: 'aaa,bbb',
      attempt_rule: 'first_finished',
      best_by_task: true,
      status: 'pending_review',
      mode: 'trainer',
      date_from: '2026-01-01',
      date_to: '2026-01-31',
      page: 2,
      page_size: 25
    })
  })

  it('не отправляет пустые и ложные фильтры', () => {
    expect(variantOverviewQuery({
      withoutGroup: false,
      bestByTask: false,
      studentIds: [],
      dateFrom: '',
      dateTo: ''
    })).toEqual({})
  })
})

describe('buildVariantOverviewParams и сброс зависимых фильтров', () => {
  it('без группы отправляет without_group и не отправляет group_id/assignment_id', () => {
    const built = buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      variantId: '10',
      scopeMode: 'without_group',
      page: 2,
      pageSize: 25
    })

    expect(built.error).toBeUndefined()
    expect(variantOverviewQuery(built.params)).toMatchObject({
      without_group: true,
      page: 2,
      page_size: 25
    })
    expect(variantOverviewQuery(built.params)).not.toHaveProperty('group_id')
    expect(variantOverviewQuery(built.params)).not.toHaveProperty('assignment_id')
  })

  it('scopeMode=group без конкретной группы не уходит запросом «все назначения»', () => {
    const result = buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      variantId: '10',
      scopeMode: 'group',
      groupId: '0'
    })

    expect(result.error).toBe('Выберите конкретную группу в фильтре области')
    expect(result.params).toBeUndefined()
  })

  it('валидирует обязательные назначение и учеников', () => {
    expect(buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      scopeMode: 'assignment',
      selectedAssignmentId: ''
    }).error).toBe('Выберите назначение в фильтре области')
    expect(buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      scopeMode: 'students',
      selectedStudentIds: []
    }).error).toBe('Выберите хотя бы одного ученика в фильтре области')
    expect(buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      scopeMode: 'students',
      selectedStudentIds: ['   ', '', '\t']
    }).error).toBe('Выберите хотя бы одного ученика в фильтре области')
  })

  it('trim/filter studentIds до валидации и сериализации', () => {
    const built = buildVariantOverviewParams({
      ...defaultOverviewFilters(),
      scopeMode: 'students',
      selectedStudentIds: ['  aaa  ', '', ' bbb ', '   ']
    })

    expect(built.error).toBeUndefined()
    expect(built.params?.studentIds).toEqual(['aaa', 'bbb'])
    expect(variantOverviewQuery(built.params)).toMatchObject({ student_ids: 'aaa,bbb' })
  })

  it('консервативный fallback page_size при 422 «Матрица слишком большая» конечен', () => {
    expect(nextPageSizeAfterMatrixError(50)).toBe(10)
    expect(nextPageSizeAfterMatrixError(200)).toBe(10)
    expect(nextPageSizeAfterMatrixError(10)).toBe(1)
    expect(nextPageSizeAfterMatrixError(5)).toBe(1)
    expect(nextPageSizeAfterMatrixError(1)).toBeNull()

    const matrixError = {
      status: 422,
      data: {
        detail: 'Матрица слишком большая: максимум 10000 ячеек на странице, уменьшите page_size'
      }
    }
    expect(isMatrixTooLargeError(matrixError)).toBe(true)
    expect(isMatrixTooLargeError({ status: 422, data: { detail: 'Некорректный attempt_rule' } })).toBe(false)
    expect(isMatrixTooLargeError({ status: 500, data: { detail: 'Матрица слишком большая' } })).toBe(false)
    expect(isMatrixTooLargeError(new Error('Матрица слишком большая'))).toBe(false)
  })

  it('сбрасывает назначение/группу, которых нет у нового варианта, и сохраняет валидные', () => {
    expect(pruneDependentVariantFilters(
      { selectedAssignmentId: '7', groupId: '3' },
      ['8'],
      ['4']
    )).toEqual({ selectedAssignmentId: '', groupId: '0' })
    expect(pruneDependentVariantFilters(
      { selectedAssignmentId: '7', groupId: '3' },
      ['7', '8'],
      ['3', '4']
    )).toEqual({ selectedAssignmentId: '7', groupId: '3' })
  })

  it('legacy tab из query трактуется явно', () => {
    expect(resolveAnalyticsTab({ tab: 'students' })).toBe('students')
    expect(resolveAnalyticsTab({ tab: 'tasks' })).toBe('tasks')
    expect(resolveAnalyticsTab({ tab: 'dynamics' })).toBe('dynamics')
    expect(resolveAnalyticsTab({ tab: 'variant' })).toBe('overview')
    expect(resolveAnalyticsTab({ tab: 'overview' })).toBe('overview')
    expect(resolveAnalyticsTab({})).toBe('overview')
    expect(resolveAnalyticsTab({ tab: 'unknown' })).toBe('overview')
    expect(resolveAnalyticsTab(undefined)).toBe('overview')
  })

  it('безопасные page_size не превышают лимит ячеек матрицы', () => {
    expect(safePageSizeOptions(1)).toEqual([10, 25, 50, 100, 200])
    expect(safePageSizeOptions(60)).toEqual([10, 25, 50, 100])
    expect(safePageSizeOptions(60, 100)).toContain(100)
    expect(safePageSizeOptions(300)).toEqual([10, 25])
    expect(safePageSizeOptions(10000)).toEqual([1])
  })

  it('clamp page_size поджимает недопустимое значение к максимальному безопасному', () => {
    expect(clampPageSizeToOptions(50, [10, 25, 50, 100])).toBe(50)
    expect(clampPageSizeToOptions(200, [10, 25, 50, 100])).toBe(100)
    expect(clampPageSizeToOptions(100, [1])).toBe(1)
    expect(clampPageSizeToOptions(undefined, [10, 25])).toBe(25)
    expect(clampPageSizeToOptions(37, [])).toBe(37)
  })

  it('назначения фильтруются по modeFilter: control = exam + simulation', () => {
    expect(assignmentMatchesMode('exam', 'control')).toBe(true)
    expect(assignmentMatchesMode('simulation', 'control')).toBe(true)
    expect(assignmentMatchesMode('trainer', 'control')).toBe(false)
    expect(assignmentMatchesMode('trainer', 'trainer')).toBe(true)
    expect(assignmentMatchesMode('exam', 'trainer')).toBe(false)
    expect(assignmentMatchesMode('simulation', 'all')).toBe(true)
    expect(assignmentMatchesMode(null, 'all')).toBe(true)
    expect(assignmentMatchesMode(null, 'control')).toBe(false)
  })

  it('KPI «Кто уже приступил» считает долю учеников с попытками', () => {
    expect(studentActivitySummary([
      { attempts_count: 2 },
      { attempts_count: 0 },
      { attempts_count: 1 },
      { attempts_count: 0 }
    ])).toEqual({ total: 4, active: 2, inactive: 2, percent: 50 })
    expect(studentActivitySummary([])).toEqual({ total: 0, active: 0, inactive: 0, percent: null })
  })
})

describe('useVariantOverview', () => {
  function makeApi(overrides: { rejectOnce?: boolean } = {}) {
    let failed = false
    const variantOverview = vi.fn(async (_id: number, _params?: VariantOverviewParams) => {
      if (overrides.rejectOnce && !failed) {
        failed = true
        throw new Error('boom')
      }
      return makeOverview()
    })
    return { analyticsApi: { variantOverview }, variantOverview }
  }

  it('legacy ?tab=students не оставляет loading и грузит вариант при возврате на вкладку', async () => {
    const activeTab = ref<AnalyticsTab>('students')
    const { analyticsApi, variantOverview } = makeApi()
    const overview = useVariantOverview({ analyticsApi, activeTab })

    overview.variantId.value = '10'
    await flushPromises()

    expect(variantOverview).not.toHaveBeenCalled()
    expect(overview.loading.value).toBe(false)
    expect(overview.errorMessage.value).toBe('')

    activeTab.value = 'overview'
    await flushPromises()

    expect(variantOverview).toHaveBeenCalledTimes(1)
    expect(overview.analytics.value).not.toBeNull()
    expect(overview.loading.value).toBe(false)
  })

  it('повторная загрузка после ошибки вызывает loadAnalytics и очищает ошибку', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    const { analyticsApi, variantOverview } = makeApi({ rejectOnce: true })
    const overview = useVariantOverview({ analyticsApi, activeTab })
    overview.variantId.value = '10'
    await flushPromises()

    expect(overview.analytics.value).toBeNull()
    expect(overview.errorMessage.value).toBeTruthy()
    expect(overview.loading.value).toBe(false)

    await overview.retry()
    await flushPromises()

    expect(variantOverview).toHaveBeenCalledTimes(2)
    expect(overview.analytics.value).not.toBeNull()
    expect(overview.errorMessage.value).toBe('')
    expect(overview.loading.value).toBe(false)
  })

  it('валидация «Выберите назначение» повторяема и не блокирует loading', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    const { analyticsApi, variantOverview } = makeApi()
    const overview = useVariantOverview({ analyticsApi, activeTab })
    overview.variantId.value = '10'
    overview.scopeMode.value = 'assignment'
    overview.selectedAssignmentId.value = ''
    await flushPromises()

    expect(variantOverview).not.toHaveBeenCalled()
    expect(overview.errorMessage.value).toBe('Выберите назначение в фильтре области')
    expect(overview.loading.value).toBe(false)

    await overview.retry()
    expect(overview.errorMessage.value).toBe('Выберите назначение в фильтре области')
    expect(overview.loading.value).toBe(false)

    overview.selectedAssignmentId.value = '7'
    await flushPromises()
    expect(variantOverview).toHaveBeenCalledWith(10, expect.objectContaining({ assignmentId: 7 }))
    expect(overview.errorMessage.value).toBe('')
  })

  it('without_group отправляет флаг withoutGroup, а group с groupId=0 не шлёт запрос', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    const { analyticsApi, variantOverview } = makeApi()
    const overview = useVariantOverview({ analyticsApi, activeTab })
    overview.variantId.value = '10'
    overview.scopeMode.value = 'without_group'
    await flushPromises()

    expect(variantOverview).toHaveBeenCalledWith(10, expect.objectContaining({ withoutGroup: true }))
    const lastParams = variantOverview.mock.calls.at(-1)![1]
    expect(lastParams).not.toHaveProperty('groupId')

    variantOverview.mockClear()
    overview.scopeMode.value = 'group'
    overview.groupId.value = '0'
    await flushPromises()
    expect(variantOverview).not.toHaveBeenCalled()
    expect(overview.errorMessage.value).toBe('Выберите конкретную группу в фильтре области')
  })

  it('сброс фильтров очищает зависимые значения и возвращает страницу на первую', async () => {
    const activeTab = ref<AnalyticsTab>('students')
    const { analyticsApi } = makeApi()
    const overview = useVariantOverview({ analyticsApi, activeTab })
    overview.variantId.value = '10'
    overview.scopeMode.value = 'assignment'
    overview.selectedAssignmentId.value = '7'
    overview.groupId.value = '3'
    overview.selectedStudentIds.value = ['student-1']
    overview.bestByTask.value = true
    overview.statusFilter.value = 'pending_review'
    overview.modeFilter.value = 'trainer'
    overview.dateFrom.value = '2026-01-01'
    overview.dateTo.value = '2026-01-31'
    overview.page.value = 3
    overview.pageSize.value = 200

    overview.resetOverviewFilters()
    await nextTick()

    expect(overview.scopeMode.value).toBe('all')
    expect(overview.selectedAssignmentId.value).toBe('')
    expect(overview.groupId.value).toBe('0')
    expect(overview.selectedStudentIds.value).toEqual([])
    expect(overview.bestByTask.value).toBe(false)
    expect(overview.statusFilter.value).toBe('all')
    expect(overview.modeFilter.value).toBe('control')
    expect(overview.dateFrom.value).toBe('')
    expect(overview.dateTo.value).toBe('')
    expect(overview.page.value).toBe(1)
    expect(overview.pageSize.value).toBe(defaultOverviewFilters().pageSize)
  })

  it('prune зависимых фильтров выполняется синхронно до запроса при смене variantId/modeFilter', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    const { analyticsApi, variantOverview } = makeApi()
    const overview = useVariantOverview({
      analyticsApi,
      activeTab,
      pruneDependentFilters: () => {
        if (overview.variantId.value === '11') {
          overview.selectedAssignmentId.value = '8'
          overview.groupId.value = '4'
        }
      }
    })
    overview.scopeMode.value = 'assignment'
    overview.selectedAssignmentId.value = '7'
    overview.variantId.value = '10'
    await flushPromises()
    variantOverview.mockClear()

    overview.variantId.value = '11'
    // Prune должен сработать немедленно, до flush watcher'ов/запроса.
    expect(overview.selectedAssignmentId.value).toBe('8')
    expect(overview.groupId.value).toBe('4')

    await flushPromises()
    expect(variantOverview).toHaveBeenCalledTimes(1)
    expect(variantOverview).toHaveBeenCalledWith(11, expect.objectContaining({ assignmentId: 8 }))
    expect(variantOverview.mock.calls.every(call => call[1]?.assignmentId !== 7)).toBe(true)
  })

  it('422 «Матрица слишком большая» уменьшает page_size и восстанавливает первую загрузку', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    let failed = false
    const variantOverview = vi.fn(async (_id: number, _params?: VariantOverviewParams) => {
      if (!failed) {
        failed = true
        throw {
          status: 422,
          data: {
            detail: 'Матрица слишком большая: максимум 10000 ячеек на странице, уменьшите page_size'
          }
        }
      }
      return makeOverview()
    })
    const overview = useVariantOverview({ analyticsApi: { variantOverview }, activeTab })
    overview.variantId.value = '10'
    await flushPromises()

    expect(variantOverview).toHaveBeenCalledTimes(2)
    expect(variantOverview.mock.calls[0]![1]?.pageSize).toBe(50)
    expect(variantOverview.mock.calls[1]![1]?.pageSize).toBe(10)
    expect(overview.pageSize.value).toBe(10)
    expect(overview.analytics.value).not.toBeNull()
    expect(overview.errorMessage.value).toBe('')
  })

  it('повторный 422 на минимальном page_size не уходит в бесконечный цикл и оставляет Retry', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    const variantOverview = vi.fn(async () => {
      throw {
        status: 422,
        data: {
          detail: 'Матрица слишком большая: максимум 10000 ячеек на странице, уменьшите page_size'
        }
      }
    })
    const overview = useVariantOverview({ analyticsApi: { variantOverview }, activeTab })
    overview.variantId.value = '10'
    await flushPromises()

    expect(variantOverview.mock.calls.map(call => call[1]?.pageSize)).toEqual([50, 10, 1])
    expect(overview.pageSize.value).toBe(1)
    expect(overview.analytics.value).toBeNull()
    expect(overview.errorMessage.value).toContain('Матрица слишком большая')

    const callsBeforeRetry = variantOverview.mock.calls.length
    await overview.retry()
    await flushPromises()
    expect(variantOverview.mock.calls.length).toBe(callsBeforeRetry + 1)
    expect(overview.errorMessage.value).toContain('Матрица слишком большая')
  })

  it('silent-refresh ошибка сохраняет последний удачный срез и отдаёт неразрушающую ошибку', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    let mode: 'ok' | 'fail' = 'ok'
    const variantOverview = vi.fn(async () => {
      if (mode === 'fail') {
        throw { status: 503, data: { detail: 'Сервис временно недоступен' } }
      }
      return makeOverview()
    })
    const overview = useVariantOverview({ analyticsApi: { variantOverview }, activeTab })
    overview.variantId.value = '10'
    await flushPromises()
    const good = overview.analytics.value
    expect(good).not.toBeNull()

    mode = 'fail'
    await overview.loadAnalytics(true)
    await flushPromises()

    expect(overview.analytics.value).toBe(good)
    expect(overview.errorMessage.value).toBe('')
    expect(overview.refreshErrorMessage.value).toBe('Сервис временно недоступен')
    expect(overview.loading.value).toBe(false)

    mode = 'ok'
    await overview.loadAnalytics(true)
    await flushPromises()
    expect(overview.refreshErrorMessage.value).toBe('')
    expect(overview.errorMessage.value).toBe('')
  })

  it('уменьшение total_pages на silent refresh возвращает page в последнюю доступную без цикла', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    let totalPages = 5
    const variantOverview = vi.fn(async (_id: number, _params?: VariantOverviewParams) => {
      return makeOverview({
        pagination: { page: 1, page_size: 50, total_rows: totalPages * 50, total_pages: totalPages }
      })
    })
    const overview = useVariantOverview({ analyticsApi: { variantOverview }, activeTab })
    overview.variantId.value = '10'
    await flushPromises()
    overview.onOverviewPageChange(3)
    await flushPromises()
    expect(overview.page.value).toBe(3)
    expect(overview.analytics.value?.pagination.total_pages).toBe(5)

    totalPages = 1
    await overview.loadAnalytics(true)
    await flushPromises()

    expect(overview.page.value).toBe(1)
    expect(overview.analytics.value?.pagination.total_pages).toBe(1)
    expect(variantOverview).toHaveBeenCalledTimes(4)
    expect(variantOverview.mock.calls.at(-1)![1]?.page).toBe(1)
    expect(overview.loading.value).toBe(false)
  })

  it('total_pages = 0 или undefined трактуется как одна страница и не зацикливает загрузку', async () => {
    const activeTab = ref<AnalyticsTab>('overview')
    let totalPages: number | undefined = 4
    const variantOverview = vi.fn(async (_id: number, _params?: VariantOverviewParams) => {
      return makeOverview({
        pagination: { page: 1, page_size: 50, total_rows: 0, total_pages: totalPages as number }
      })
    })
    const overview = useVariantOverview({ analyticsApi: { variantOverview }, activeTab })
    overview.variantId.value = '10'
    await flushPromises()
    overview.onOverviewPageChange(3)
    await flushPromises()
    expect(overview.page.value).toBe(3)

    totalPages = 0
    await overview.loadAnalytics(true)
    await flushPromises()

    expect(overview.page.value).toBe(1)
    expect(variantOverview).toHaveBeenCalledTimes(4)
    expect(variantOverview.mock.calls.at(-1)![1]?.page).toBe(1)
    expect(overview.loading.value).toBe(false)

    // Повторный silent refresh с undefined тоже возвращает на 1 без бесконечных запросов.
    overview.onOverviewPageChange(2)
    await flushPromises()
    totalPages = undefined
    await overview.loadAnalytics(true)
    await flushPromises()
    expect(overview.page.value).toBe(1)
    expect(overview.loading.value).toBe(false)
    const callCount = variantOverview.mock.calls.length
    await new Promise(resolve => setTimeout(resolve, 0))
    await flushPromises()
    expect(variantOverview.mock.calls.length).toBe(callCount)
  })
})

describe('статусы матрицы и режимы попыток', () => {
  it('подписывает все шесть статусов ячеек', () => {
    expect(cellStatusLabel('not_started')).toBe('Не начинал')
    expect(cellStatusLabel('no_answer')).toBe('Нет ответа')
    expect(cellStatusLabel('incorrect')).toBe('Неверно')
    expect(cellStatusLabel('partial')).toBe('Частично')
    expect(cellStatusLabel('correct')).toBe('Верно')
    expect(cellStatusLabel('на_проверке')).toBe('На проверке')
  })

  it('не начинавший ученик не маскируется под «нет ответа»', () => {
    expect(cellDisplayStatus('no_answer', 'not_started')).toBe('not_started')
    expect(cellDisplayStatus('no_answer', 'in_progress')).toBe('no_answer')
    expect(cellDisplayStatus('на_проверке', 'finished')).toBe('на_проверке')
  })

  it('best_by_task явно подписан и не даёт ссылку на фиктивную попытку', () => {
    expect(overviewModeLabel(true, 'last_finished')).toBe(BEST_BY_TASK_LABEL)
    expect(BEST_BY_TASK_LABEL).toContain('не отдельная попытка')
    expect(attemptRuleLabel('best_finished')).toContain('Лучшая')
    expect(resolveCellAttemptId({ attempt_id: 'attempt-1' }, true)).toBeNull()
    expect(resolveCellAttemptId({ attempt_id: 'attempt-1' }, false)).toBe('attempt-1')
    expect(resolveCellAttemptId({ attempt_id: null }, false)).toBeNull()
    expect(resolveCellAttemptId({ attempt_id: '   ' }, false)).toBeNull()
  })

  it('подписи правила попыток mode-aware: в тренажёре участвуют черновики', () => {
    expect(attemptRuleLabel('last_finished')).toBe('Последняя завершённая попытка')
    expect(attemptRuleLabel('last_finished', 'trainer')).toContain('черновики тренажёра')
    expect(attemptRuleLabel('all', 'trainer')).toContain('учитываемые в статистике')
    expect(attemptRuleLabel('all', 'trainer')).not.toContain('stat-eligible')
    expect(attemptRuleOptions('control')[0]?.label).toBe('Последняя завершённая')
    expect(attemptRuleOptions('trainer')[0]?.label).toContain('черновики тренажёра')
    expect(attemptRuleHint('trainer')).toContain('черновики')
    expect(attemptRuleHint('control')).toBe('')
  })

  it('подписи правила попыток в режиме all включают контрольные и черновики тренажёра', () => {
    const allOption = attemptRuleOptions('all').find(option => option.value === 'all')
    expect(allOption?.label).toContain('завершённые контрольные')
    expect(allOption?.label).toContain('черновики тренажёра')
    expect(allOption?.label).not.toBe('Все завершённые попытки')
    for (const option of attemptRuleOptions('all')) {
      expect(option.label).toContain('черновики тренажёра')
    }

    const labelAll = attemptRuleLabel('all', 'all')
    expect(labelAll).toContain('завершённые попытки')
    expect(labelAll).toContain('черновики тренажёра')
    expect(labelAll).not.toBe('Все завершённые попытки')
    expect(attemptRuleLabel('last_finished', 'all')).toContain('черновики тренажёра')
  })

  it('не считает pending trainer draft (в т.ч. best_by_task) более новой попыткой', () => {
    const sameBestByTaskDraft = {
      status: 'in_progress' as const,
      result_status: 'pending_review' as const,
      attempt_id: null,
      live_attempt_id: 'attempt-1',
      is_finished: false,
      latest_attempt_mode: 'trainer' as const,
      latest_is_finished: false,
      latest_is_draft: true,
      latest_is_live_only: false,
      latest_stat_eligible: true
    }
    expect(newerUnfinishedAttemptKind(sameBestByTaskDraft)).toBeNull()
    expect(newerUnfinishedAttemptNotice(sameBestByTaskDraft)).toBeNull()

    // Незавершённый выбранный черновик с тем же id, что и latest, — не «более новая» попытка.
    expect(newerUnfinishedAttemptKind({
      status: 'in_progress',
      result_status: 'pending_review',
      attempt_id: 'attempt-1',
      live_attempt_id: 'attempt-1',
      is_finished: false,
      latest_is_draft: true,
      latest_stat_eligible: true
    })).toBeNull()

    // Реально другая (более новая) попытка остаётся заметной.
    expect(newerUnfinishedAttemptKind({
      status: 'in_progress',
      result_status: 'pending_review',
      attempt_id: 'attempt-1',
      live_attempt_id: 'attempt-2',
      is_finished: true,
      latest_attempt_mode: 'trainer',
      latest_is_draft: true,
      latest_stat_eligible: true
    })).toBe('trainer_draft')
  })

  it('различает более новую live-only и trainer-черновик по метаданным latest-попытки', () => {
    const base = {
      status: 'in_progress' as const,
      result_status: 'finished' as const
    }
    expect(newerUnfinishedAttemptKind(base)).toBeNull()
    expect(newerUnfinishedAttemptKind({
      ...base,
      latest_is_live_only: true,
      latest_stat_eligible: false,
      latest_is_draft: true
    })).toBe('live_only')
    expect(newerUnfinishedAttemptKind({
      ...base,
      latest_is_live_only: false,
      latest_stat_eligible: true,
      latest_is_draft: true,
      latest_attempt_mode: 'trainer'
    })).toBe('trainer_draft')
    expect(newerUnfinishedAttemptNotice({
      ...base,
      latest_is_live_only: true
    })?.label).toBe('Новая попытка, не в зачёте')
    expect(newerUnfinishedAttemptNotice({
      ...base,
      latest_is_live_only: true
    })?.title).toBe('Незавершённая проверочная — не учитывается в статистике')
    expect(newerUnfinishedAttemptNotice({
      ...base,
      latest_stat_eligible: true,
      latest_is_draft: true
    })?.label).toBe('Есть более новая незавершённая попытка (учтена)')
  })

  it('подписи stat-eligible mode-aware: контроль — только завершённые, тренажёр/all — с черновиками', () => {
    expect(statEligibleModeLabel('control')).toBe('завершённые попытки')
    expect(statEligibleModeLabel('exam')).toBe('завершённые попытки')
    expect(statEligibleModeLabel('simulation')).toBe('завершённые попытки')
    expect(statEligibleModeLabel('trainer')).toBe('завершённые попытки и черновики тренажёра')
    expect(statEligibleModeLabel('all')).toBe('завершённые попытки и черновики тренажёра')
    expect(statEligibleIncludesTrainerDrafts('control')).toBe(false)
    expect(statEligibleIncludesTrainerDrafts('trainer')).toBe(true)
    expect(statEligibleIncludesTrainerDrafts('all')).toBe(true)

    const controlFunnel = displayFunnel(makeOverview().funnel, 'control')
    const statStepControl = controlFunnel.find(step => step.key === 'stat_eligible')
    expect(statStepControl?.hint).toContain('завершённые попытки')
    expect(statStepControl?.hint).not.toContain('черновики тренажёра')

    const trainerFunnel = displayFunnel(makeOverview().funnel, 'trainer')
    const statStepTrainer = trainerFunnel.find(step => step.key === 'stat_eligible')
    expect(statStepTrainer?.hint).toContain('завершённые попытки и черновики тренажёра')

    const allHints = controlFunnel.map(step => step.hint).join(' ')
    expect(allHints).not.toContain('(live)')
    expect(allHints).not.toContain('trainer-')
    expect(controlFunnel.find(step => step.key === 'trainer_drafts')?.hint)
      .toContain('Черновики тренажёра')
    expect(controlFunnel.find(step => step.key === 'in_progress')?.hint)
      .toBe('Последняя попытка ещё не завершена')
  })

  it('сортирует задания от проблемных к успешным, без оценки — первыми', () => {
    const sorted = sortTasksByDifficulty([
      { ...makeOverview().tasks[0], order: 1, raw_score_percent: 90 },
      { ...makeOverview().tasks[0], order: 2, raw_score_percent: null },
      { ...makeOverview().tasks[0], order: 3, raw_score_percent: 20 }
    ])
    expect(sorted.map(task => task.order)).toEqual([2, 3, 1])
  })
})

describe('VariantOverview', () => {
  it('показывает явную подпись best_by_task и не делает ячейки/строки ссылками на попытку', async () => {
    const overview = makeOverview({ best_by_task: true })
    overview.matrix.students[0]!.attempt_id = null
    overview.matrix.cells['student-1:assignment-1']!['1']!.attempt_id = null
    overview.students[0]!.attempt_id = null
    overview.attempt_rule = 'all'

    const wrapper = mountOverview(overview)

    expect(wrapper.text()).toContain(BEST_BY_TASK_LABEL)
    expect(wrapper.find('.matrix-cell--clickable').exists()).toBe(false)
    const reviewButtons = wrapper.findAll('button').filter(button => button.text().includes('Разбор'))
    expect(reviewButtons.length).toBeGreaterThan(0)
    expect(reviewButtons.every(button => button.attributes('disabled') !== undefined)).toBe(true)
    await reviewButtons[0]!.trigger('click')
    expect(wrapper.emitted('open-attempt')).toBeUndefined()
  })

  it('показывает live/result статусы раздельно, funnel in_progress и метаданные «без группы»', () => {
    const overview = makeOverview()
    overview.context.without_group = true
    overview.matrix.students[0]!.group_id = null
    overview.matrix.students[0]!.group_name = null
    overview.matrix.students[0]!.assignment_group_id = 5
    overview.matrix.students[0]!.status = 'in_progress'
    overview.matrix.students[0]!.live_status = 'in_progress'
    overview.matrix.students[0]!.result_status = 'finished'
    overview.matrix.students[0]!.latest_is_live_only = true
    overview.matrix.students[0]!.latest_stat_eligible = false
    overview.matrix.students[0]!.latest_is_draft = true
    overview.students[0]!.group_id = null
    overview.students[0]!.group_name = null
    overview.students[0]!.assignment_group_id = 5
    overview.students[0]!.status = 'in_progress'
    overview.students[0]!.live_status = 'in_progress'
    overview.students[0]!.result_status = 'finished'
    overview.students[0]!.latest_is_live_only = true
    overview.students[0]!.latest_stat_eligible = false
    overview.students[0]!.latest_is_draft = true
    overview.students[0]!.pending_count = 2
    overview.funnel.in_progress = { count: 1, total: 1 }

    const wrapper = mountOverview(overview)

    expect(wrapper.text()).toContain('В процессе')
    expect(wrapper.text()).toContain('Результат: Завершил')
    expect(wrapper.text()).toContain('На проверке: 2')
    expect(wrapper.text()).toContain('Новая попытка, не в зачёте')
    expect(wrapper.find('tbody th[scope="row"]').text()).toContain('Без группы · назначение группы #5')
    expect(wrapper.text()).toContain('Без группы · назначение группы #5')
  })

  it('новый trainer-черновик поверх результата помечается нейтрально как учтённый, а не live-only', () => {
    const overview = makeOverview()
    for (const row of [overview.students[0]!, overview.matrix.students[0]!]) {
      row.status = 'in_progress'
      row.result_status = 'finished'
      row.latest_attempt_mode = 'trainer'
      row.latest_is_finished = false
      row.latest_is_draft = true
      row.latest_is_live_only = false
      row.latest_stat_eligible = true
    }

    const wrapper = mountOverview(overview)
    const text = wrapper.text()
    const rowsText = wrapper.findAll('tbody').map(tbody => tbody.text()).join(' ')

    expect(text).toContain('Есть более новая незавершённая попытка (учтена)')
    expect(rowsText).not.toContain('Новая попытка, не в зачёте')
    const notice = wrapper.findAll('span').find(span => span.text() === 'Есть более новая незавершённая попытка (учтена)')
    expect(notice?.classes()).toContain('text-muted')
    expect(notice?.attributes('title')).toContain('учтён в статистике')
  })

  it('матрица берёт assignment_group_id из students по row_key, если backend не прислал его в строке матрицы', () => {
    const overview = makeOverview()
    overview.context.without_group = true
    const matrixRow = overview.matrix.students[0]!
    matrixRow.group_id = null
    matrixRow.group_name = null
    delete matrixRow.assignment_group_id
    overview.students[0]!.group_id = null
    overview.students[0]!.group_name = null
    overview.students[0]!.assignment_group_id = 7

    const wrapper = mountOverview(overview)

    expect(wrapper.find('tbody th[scope="row"]').text()).toContain('Без группы · назначение группы #7')
  })

  it('представление tasks показывает показатели по заданиям без матрицы и учеников', () => {
    const wrapper = mount(VariantOverview, {
      props: { overview: makeOverview(), view: 'tasks' },
      global: { stubs }
    })
    const text = wrapper.text()
    expect(text).toContain('Показатели по заданиям')
    expect(text).toContain('Сложность заданий')
    expect(text).not.toContain('Ученики × задания')
  })

  it('представление overview по умолчанию не дублирует таблицу показателей по заданиям', () => {
    const wrapper = mountOverview(makeOverview())
    expect(wrapper.text()).not.toContain('Показатели по заданиям')
    expect(wrapper.text()).toContain('Ученики × задания')
  })

  it('подпись знаменателя использует period/selected attempts и не называет их «в расчёте»', () => {
    const overview = makeOverview()
    overview.denominator.attempts_count = 1
    overview.denominator.period_attempts_count = 3
    overview.denominator.selected_attempts_count = 2

    const wrapper = mountOverview(overview)
    const text = wrapper.text()

    expect(text).toContain('попыток в срезе: 3')
    expect(text).toContain('выбрано попыток: 2')
    expect(text).not.toContain('попыток в расчёте')
  })

  it('показывает пустые состояния без учеников, заданий и результатов', () => {
    const overview = makeOverview({
      denominator: {
        assignments_count: 0,
        students_count: 0,
        attempts_count: 0,
        period_attempts_count: 0,
        selected_attempts_count: 0,
        attempts_all_time_count: 0,
        finished_attempts_count: 0,
        draft_attempts_count: 0,
        live_attempts_count: 0,
        stat_eligible_attempts_count: 0,
        finished_count: 0,
        draft_count: 0,
        live_count: 0,
        stat_eligible_count: 0,
        rows_count: 0,
        metrics_rows_count: 0
      },
      tasks: [],
      matrix: { students: [], tasks: [], cells: {} },
      distribution: { primary: [], test: [], total_finished: 0 },
      students: [],
      pagination: { page: 1, page_size: 50, total_rows: 0, total_pages: 0 }
    })
    const wrapper = mountOverview(overview)

    expect(wrapper.text()).toContain('В выбранном срезе нет учеников')
    expect(wrapper.text()).toContain('Нет учитываемых в статистике результатов')
    expect(wrapper.text()).toContain('В варианте нет заданий')
  })

  it('показывает pending отдельно и ведёт pending-ячейку в проверку, а не в разбор попытки', async () => {
    const overview = makeOverview()
    overview.tasks[0]!.pending_count = 1
    overview.tasks[0]!.correct_count = 0
    overview.tasks[0]!.earned_points = 0
    overview.tasks[0]!.max_points_total = 0
    overview.tasks[0]!.raw_score_percent = null
    overview.matrix.students[0]!.status = 'pending_review'
    overview.matrix.cells['student-1:assignment-1']!['1'] = {
      status: 'на_проверке',
      points: null,
      max_points: 1,
      attempt_id: 'attempt-pending',
      answered_at: null,
      answer: 'ответ'
    }
    overview.students[0]!.status = 'pending_review'

    const wrapper = mountOverview(overview)

    expect(wrapper.text()).toContain('Ожидают проверки')
    expect(wrapper.text()).toContain('На проверке')
    const cell = wrapper.find('.matrix-cell--clickable')
    expect(cell.exists()).toBe(true)
    expect(cell.attributes('title')).toContain('На проверке')
    await cell.trigger('click')
    expect(wrapper.emitted('open-review')).toEqual([[{ student_id: 'student-1', username: 'ivan' }]])
    expect(wrapper.emitted('open-attempt')).toBeUndefined()
  })

  it('показывает пагинацию и испускает смену страницы', async () => {
    const overview = makeOverview({
      pagination: { page: 1, page_size: 50, total_rows: 51, total_pages: 2 }
    })
    const wrapper = mountOverview(overview)

    expect(wrapper.text()).toContain('Страница 1 из 2')
    const next = wrapper.findAll('button').find(button => button.text().includes('Вперёд'))
    expect(next).toBeTruthy()
    await next!.trigger('click')
    expect(wrapper.emitted('update:page')).toEqual([[2]])
  })

  it('использует стабильный row_key матрицы при нескольких назначениях ученика', () => {
    const overview = makeOverview()
    overview.matrix.students = [
      { ...overview.matrix.students[0]!, row_key: 'student-1:assignment-1', assignment_id: 1 },
      { ...overview.matrix.students[0]!, row_key: 'student-1:assignment-2', assignment_id: 2, group_name: 'Группа 2' }
    ]
    overview.students = [
      { ...overview.students[0]!, row_key: 'student-1:assignment-1', assignment_id: 1 },
      { ...overview.students[0]!, row_key: 'student-1:assignment-2', assignment_id: 2, group_name: 'Группа 2' }
    ]
    overview.matrix.cells = {
      'student-1:assignment-1': {
        1: { status: 'correct', points: 1, max_points: 1, attempt_id: 'attempt-1', answered_at: null, answer: '42' }
      },
      'student-1:assignment-2': {
        1: { status: 'incorrect', points: 0, max_points: 1, attempt_id: 'attempt-2', answered_at: null, answer: '0' }
      }
    }
    const wrapper = mountOverview(overview)

    expect(wrapper.findAll('tr[data-row-key]').map(row => row.attributes('data-row-key')))
      .toEqual([
        'student-1:assignment-1',
        'student-1:assignment-2',
        'student-1:assignment-1',
        'student-1:assignment-2'
      ])
  })

  it('best_by_task разрешает «Проверить» по pending-ученику, но не разбор агрегата', () => {
    const overview = makeOverview({ best_by_task: true })
    overview.matrix.students[0]!.attempt_id = null
    overview.matrix.students[0]!.status = 'pending_review'
    overview.matrix.cells['student-1:assignment-1']!['1']!.attempt_id = null
    overview.students[0]!.attempt_id = null
    overview.students[0]!.status = 'pending_review'
    overview.students[0]!.result_status = 'pending_review'
    overview.students[0]!.pending_count = 1

    const wrapper = mountOverview(overview)
    const checkButton = wrapper.findAll('button').find(button => button.text().includes('Проверить'))
    const reviewButton = wrapper.findAll('button').find(button => button.text().includes('Разбор'))

    expect(checkButton).toBeTruthy()
    expect(checkButton!.attributes('disabled')).toBeUndefined()
    expect(checkButton!.attributes('data-to')).toBe('/dashboard/reviews')
    expect(reviewButton!.attributes('disabled')).toBeDefined()
  })

  it('«Проверить» включается только при pending_count>0 или result_status=pending_review, а не по attempt_id', () => {
    const makeRowOverview = (patch: {
      pending_count?: number
      result_status?: 'finished' | 'pending_review'
    }) => {
      const overview = makeOverview()
      const row = overview.students[0]!
      row.attempt_id = 'attempt-1'
      row.status = 'finished'
      row.result_status = patch.result_status ?? 'finished'
      row.pending_count = patch.pending_count ?? 0
      return overview
    }

    const finishedWithAttempt = mountOverview(makeRowOverview({}))
    const finishedButton = finishedWithAttempt
      .findAll('button')
      .find(button => button.text().includes('Проверить'))
    expect(finishedButton!.attributes('disabled')).toBeDefined()

    const resultPending = mountOverview(makeRowOverview({ result_status: 'pending_review' }))
    const resultButton = resultPending
      .findAll('button')
      .find(button => button.text().includes('Проверить'))
    expect(resultButton!.attributes('disabled')).toBeUndefined()

    const countPending = mountOverview(makeRowOverview({ pending_count: 2 }))
    const countButton = countPending
      .findAll('button')
      .find(button => button.text().includes('Проверить'))
    expect(countButton!.attributes('disabled')).toBeUndefined()
  })

  it('best_by_task pending-ячейка ведёт в очередь проверки без фиктивной ссылки на попытку', async () => {
    const overview = makeOverview({ best_by_task: true })
    overview.matrix.students[0]!.attempt_id = null
    overview.students[0]!.attempt_id = null
    overview.matrix.cells['student-1:assignment-1']!['1'] = {
      status: 'на_проверке',
      points: null,
      max_points: 1,
      attempt_id: null,
      answered_at: null,
      answer: 'ответ'
    }
    const wrapper = mountOverview(overview)

    const cell = wrapper.find('.matrix-cell--clickable')
    expect(cell.exists()).toBe(true)
    expect(cell.attributes('data-cell-attempt-id')).toBeUndefined()
    expect(cell.attributes('aria-label')).toContain('Открыть очередь проверки')
    await cell.trigger('click')
    expect(wrapper.emitted('open-review')).toEqual([[{ student_id: 'student-1', username: 'ivan' }]])
    expect(wrapper.emitted('open-attempt')).toBeUndefined()
  })

  it('показывает в подписи ячейки ответ ученика и верный ответ задания', () => {
    const overview = makeOverview()
    overview.matrix.tasks[0]!.correct_answer = '42'
    overview.matrix.cells['student-1:assignment-1']!['1'] = {
      status: 'incorrect',
      points: 0,
      max_points: 1,
      attempt_id: 'attempt-1',
      answered_at: null,
      answer: '41'
    }
    const wrapper = mountOverview(overview)
    const cell = wrapper.find('.matrix-cell--clickable')

    expect(cell.attributes('title')).toContain('Ответ: 41 · Верный ответ: 42')
    expect(cell.attributes('aria-label')).toContain('Ответ: 41')
    expect(cell.attributes('aria-label')).toContain('Верный ответ: 42')
  })

  it('не добавляет верный ответ в подпись, если correct_answer пустой или null', () => {
    for (const correctAnswer of [undefined, null, '', '   ']) {
      const overview = makeOverview()
      overview.matrix.tasks[0]!.correct_answer = correctAnswer
      const wrapper = mountOverview(overview)
      const cell = wrapper.find('.matrix-cell--clickable')

      expect(cell.attributes('title')).toContain('Ответ: 42')
      expect(cell.attributes('title')).not.toContain('Верный ответ')
      expect(cell.attributes('aria-label')).not.toContain('Верный ответ')
    }
  })

  it('показывает рядом с именем ученика компактную подпись «решено/всего»', () => {
    const overview = makeOverview()
    overview.matrix.students[0]!.solved_count = 5
    overview.matrix.students[0]!.total_tasks_count = 10

    const wrapper = mountOverview(overview)
    const score = wrapper.find('.matrix-row-score')

    expect(score.exists()).toBe(true)
    expect(score.text()).toBe('5/10')
    expect(score.attributes('title')).toContain('Решено 5 из 10 заданий')
  })

  it('не показывает «0/0», если solved/total в ответе API отсутствуют', () => {
    const wrapper = mountOverview(makeOverview())
    const rowHeader = wrapper.find('tbody th[scope="row"]')

    expect(wrapper.find('.matrix-row-score').exists()).toBe(false)
    expect(rowHeader.text()).not.toContain('0/0')
  })

  it('матрица использует th scope=col/row, aria-label и native button без дублирующих role/tabindex/keydown', async () => {
    const overview = makeOverview()
    overview.matrix.students[0]!.status = 'not_started'
    overview.matrix.students[0]!.attempt_id = null
    overview.matrix.cells['student-1:assignment-1']!['1'] = {
      status: 'no_answer',
      points: null,
      max_points: 1,
      attempt_id: null,
      answered_at: null,
      answer: null
    }

    const wrapper = mountOverview(overview)

    expect(wrapper.find('thead th[scope="col"]').exists()).toBe(true)
    expect(wrapper.find('tbody th[scope="row"]').exists()).toBe(true)
    expect(wrapper.findAll('thead th[scope="col"]').length).toBe(2)

    const staticCell = wrapper.find('[data-cell-status="not_started"]')
    expect(staticCell.exists()).toBe(true)
    expect(staticCell.text()).toContain('Не начинал')

    // Кликабельная ячейка: нативный <button>, без ручных role/tabindex/keydown.
    overview.matrix.students[0]!.attempt_id = 'attempt-1'
    overview.matrix.students[0]!.status = 'finished'
    overview.matrix.cells['student-1:assignment-1']!['1'] = {
      status: 'correct',
      points: 1,
      max_points: 1,
      attempt_id: 'attempt-1',
      answered_at: null,
      answer: '42'
    }
    const clickableWrapper = mountOverview(overview)
    const cell = clickableWrapper.find('.matrix-cell--clickable')
    expect(cell.element.tagName).toBe('BUTTON')
    expect(cell.attributes('type')).toBe('button')
    expect(cell.attributes('role')).toBeUndefined()
    expect(cell.attributes('tabindex')).toBeUndefined()
    expect(cell.attributes('data-cell-attempt-id')).toBe('attempt-1')
    expect(cell.attributes('aria-label')).toContain('Верно')
    expect(cell.attributes('aria-label')).toContain('Открыть разбор попытки')
    await cell.trigger('click')
    expect(clickableWrapper.emitted('open-attempt')).toEqual([[{ attemptId: 'attempt-1', username: 'ivan' }]])
  })

  it('показывает trainer-черновик как учтённый в статистике, с counters и без длительности', () => {
    const overview = makeOverview()
    const row = overview.students[0]!
    row.status = 'in_progress'
    row.result_status = 'in_progress'
    row.is_finished = false
    row.is_draft = true
    row.stat_eligible = true
    row.is_live_only = false
    row.score = 1
    row.execution_time_minutes = null
    row.finished_attempts_count = 0
    row.draft_attempts_count = 1
    row.live_attempts_count = 0
    row.stat_eligible_attempts_count = 1
    row.finished_count = 0
    row.draft_count = 1
    row.live_count = 0
    row.stat_eligible_count = 1

    const matrixRow = overview.matrix.students[0]!
    matrixRow.status = 'in_progress'
    matrixRow.result_status = 'in_progress'
    matrixRow.is_finished = false
    matrixRow.is_draft = true
    matrixRow.stat_eligible = true
    matrixRow.is_live_only = false
    matrixRow.finished_attempts_count = 0
    matrixRow.draft_attempts_count = 1
    matrixRow.live_attempts_count = 0
    matrixRow.stat_eligible_attempts_count = 1

    overview.denominator.finished_attempts_count = 0
    overview.denominator.draft_attempts_count = 1
    overview.denominator.live_attempts_count = 0
    overview.denominator.stat_eligible_attempts_count = 1
    overview.funnel.finished = { count: 0, total: 1 }
    overview.funnel.trainer_drafts = { count: 1, total: 1 }
    overview.funnel.stat_eligible = { count: 1, total: 1 }

    const wrapper = mountOverview(overview)
    const text = wrapper.text()

    expect(text).toContain('Черновик тренажёра')
    expect(text).toContain('черновиков тренажёра: 1')
    expect(text).toContain('в статистике: 1')
    expect(text).toContain('завершено: 0')
    expect(text).toContain('Учитывается в статистике')
    const durationHeader = wrapper.findAll('th').find(th => th.text().includes('Длительность'))
    expect(durationHeader?.attributes('title')).toContain('только для завершённых')
  })

  it('best_by_task trainer draft со stat_eligible и is_draft=false подписывает длительность как черновик тренажёра', () => {
    const overview = makeOverview({ best_by_task: true })
    const row = overview.students[0]!
    row.status = 'in_progress'
    row.result_status = 'in_progress'
    row.is_finished = false
    row.is_draft = false
    row.stat_eligible = true
    row.is_live_only = false
    row.latest_attempt_mode = 'trainer'
    row.latest_is_finished = false
    row.latest_is_draft = true
    row.latest_is_live_only = false
    row.latest_stat_eligible = true

    const wrapper = mountOverview(overview)
    const durationCell = wrapper.findAll('td').find(cell =>
      cell.attributes('title')?.includes('длительность только по завершённым попыткам')
    )
    expect(durationCell?.attributes('title')).toContain('Черновик тренажёра')
    expect(durationCell?.attributes('title')).not.toContain('Незавершённая проверочная')
  })

  it('best_by_task pending trainer draft не показывает уведомление о более новой попытке', () => {
    const overview = makeOverview({ best_by_task: true })
    const row = overview.students[0]!
    row.status = 'in_progress'
    row.result_status = 'pending_review'
    row.is_finished = false
    row.is_draft = false
    row.stat_eligible = true
    row.is_live_only = false
    row.latest_attempt_mode = 'trainer'
    row.latest_is_finished = false
    row.latest_is_draft = true
    row.latest_is_live_only = false
    row.latest_stat_eligible = true
    row.live_attempt_id = row.attempt_id
    row.attempt_id = null

    const wrapper = mountOverview(overview)
    expect(wrapper.text()).not.toContain('Есть более новая незавершённая попытка (учтена)')
  })

  it('показывает exam/simulation live-only отдельно и не считает в знаменателе', () => {
    const overview = makeOverview()
    const row = overview.students[0]!
    row.status = 'in_progress'
    row.result_status = 'in_progress'
    row.is_finished = false
    row.is_draft = true
    row.stat_eligible = false
    row.is_live_only = true
    row.score = null
    row.execution_time_minutes = null
    row.finished_attempts_count = 0
    row.draft_attempts_count = 0
    row.live_attempts_count = 1
    row.stat_eligible_attempts_count = 0
    for (const key of ['finished_count', 'draft_count', 'stat_eligible_count'] as const) {
      row[key] = 0
    }
    row.live_count = 1

    const matrixRow = overview.matrix.students[0]!
    matrixRow.status = 'in_progress'
    matrixRow.is_finished = false
    matrixRow.is_draft = true
    matrixRow.stat_eligible = false
    matrixRow.is_live_only = true
    matrixRow.finished_attempts_count = 0
    matrixRow.draft_attempts_count = 0
    matrixRow.live_attempts_count = 1
    matrixRow.stat_eligible_attempts_count = 0

    overview.denominator.finished_attempts_count = 0
    overview.denominator.draft_attempts_count = 0
    overview.denominator.live_attempts_count = 1
    overview.denominator.stat_eligible_attempts_count = 0
    overview.funnel.finished = { count: 0, total: 1 }
    overview.funnel.live = { count: 1, total: 1 }
    overview.funnel.stat_eligible = { count: 0, total: 1 }

    const wrapper = mountOverview(overview)
    const text = wrapper.text()

    expect(text).toContain('Новая попытка, не в зачёте')
    expect(text).toContain('не в зачёте: 1')
    expect(text).not.toContain('Live-only')
    expect(text).not.toContain('live-only')
    expect(text).toContain('в статистике: 0')
    expect(text).toContain('черновиков тренажёра: 0')
    expect(text).not.toContain('Черновик тренажёра')
  })

  it('pending «на проверке» остаётся отдельным статусом без подмены черновиком/live', () => {
    const overview = makeOverview()
    const row = overview.students[0]!
    row.status = 'pending_review'
    row.result_status = 'pending_review'
    row.pending_count = 2
    row.score = null
    row.raw_score_percent = null
    overview.matrix.students[0]!.status = 'pending_review'
    overview.matrix.students[0]!.result_status = 'pending_review'
    overview.funnel.pending_review = { count: 1, total: 1 }
    overview.funnel.reviewed = { count: 0, total: 1 }

    const wrapper = mountOverview(overview)
    const text = wrapper.text()
    const rowsText = wrapper.findAll('tbody').map(tbody => tbody.text()).join(' ')

    expect(text).toContain('Ожидают проверки')
    expect(text).toContain('На проверке: 2')
    expect(rowsText).not.toContain('Черновик тренажёра')
    expect(rowsText).not.toContain('Новая попытка, не в зачёте')
  })

  it('подписи stat-eligible в VariantOverview mode-aware (контроль vs тренажёр)', () => {
    const control = mountOverview(makeOverview())
    const controlText = control.text()
    expect(controlText).toContain('Учитываемых в статистике результатов (завершённые попытки)')
    expect(controlText).not.toContain('завершённые попытки и черновики тренажёра')
    const controlTh = control.findAll('th').find(th => th.text() === 'Учитывается в статистике')
    expect(controlTh?.attributes('title')).toContain('завершённые попытки')
    expect(controlTh?.attributes('title')).not.toContain('черновики тренажёра')

    const controlEmpty = mountOverview(makeOverview({
      distribution: { primary: [], test: [], total_finished: 0 }
    }))
    expect(controlEmpty.text())
      .toContain('Гистограмма появится после первой завершённой попытки в выбранном срезе.')
    expect(controlEmpty.text()).not.toContain('или черновика тренажёра')

    const trainerOverview = makeOverview()
    trainerOverview.context.mode = 'trainer'
    const trainer = mountOverview(trainerOverview)
    expect(trainer.text())
      .toContain('Учитываемых в статистике результатов (завершённые попытки и черновики тренажёра)')
    const trainerTh = trainer.findAll('th').find(th => th.text() === 'Учитывается в статистике')
    expect(trainerTh?.attributes('title')).toContain('завершённые попытки и черновики тренажёра')

    const trainerEmpty = mountOverview(makeOverview({
      context: { ...makeOverview().context, mode: 'trainer' },
      distribution: { primary: [], test: [], total_finished: 0 }
    }))
    expect(trainerEmpty.text())
      .toContain('Гистограмма появится после первой завершённой попытки или черновика тренажёра в выбранном срезе.')
  })

  it('в основном срезе варианта нет scatter и дублирующих doughnut-графиков', () => {
    const componentSource = readFileSync(
      resolve(process.cwd(), 'app/components/analytics/VariantOverview.vue'),
      'utf8'
    )
    const pageSource = readFileSync(
      resolve(process.cwd(), 'app/pages/dashboard/analytics.vue'),
      'utf8'
    )

    expect(componentSource).not.toContain('AnalyticsScatterChart')
    expect(componentSource).not.toContain('AnalyticsDoughnutChart')
    expect(componentSource).not.toContain('role="button"')
    expect(componentSource).not.toContain('tabindex="0"')
    expect(componentSource).not.toContain('keydown.enter')
    expect(componentSource).not.toContain('keydown.space')
    expect(pageSource).not.toContain('AnalyticsScatterChart')
    expect(pageSource).not.toContain('scatterChartOptions')
    expect(pageSource).not.toContain('solvedPieData')
    expect(pageSource).not.toContain('AnalyticsDoughnutChart')
    expect(pageSource).not.toContain('doughnutChartOptions')
    expect(pageSource).toContain('useVariantOverview')
    expect(pageSource).toContain('studentsActivity')
    expect(pageSource).toContain('refreshErrorMessage')
    expect(pageSource).toContain('studentsRefreshError')
  })
})
