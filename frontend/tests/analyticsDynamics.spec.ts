import { flushPromises, mount } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'
import { describe, expect, it, vi } from 'vitest'

import Dynamics from '../app/components/analytics/Dynamics.vue'
import GroupTimeSeries from '../app/components/analytics/GroupTimeSeries.vue'
import TaskHeatmap from '../app/components/analytics/TaskHeatmap.vue'
import { useAnalyticsDynamics } from '../app/composables/useAnalyticsDynamics'
import type {
  DynamicsAttemptPoint,
  DynamicsGroupTimePoint,
  DynamicsHeatmapTask,
  DynamicsParams,
  DynamicsPeriodGranularity,
  DynamicsResponse
} from '../app/types/api'
import {
  DYNAMICS_ALL_OPTION,
  attemptDrilldown,
  buildDynamicsParams,
  defaultDynamicsFilters,
  dynamicsAssignmentTargetApplies,
  dynamicsFiltersForAssignment,
  dynamicsGranularityLabel,
  dynamicsPointDurationMinutes,
  dynamicsPointMoment,
  dynamicsPointStatusColor,
  dynamicsPointStatusLabel,
  dynamicsQuery,
  dynamicsSampleCaption,
  dynamicsSeriesKey,
  groupAttemptSeries,
  groupSeriesCaption,
  groupSeriesScopeCaption,
  groupTimePeriodLabel,
  groupTimePointDisplay,
  groupTimePointIsEmpty,
  groupTimeSeriesCaption,
  heatmapCellHint,
  heatmapCellText,
  heatmapCellTone,
  heatmapTaskKey,
  periodStartLabel,
  seriesLabel,
  sortAttemptsNewestFirst,
  sortHeatmapTasks,
  type BuildDynamicsParamsResult,
  type DynamicsFilterState
} from '../app/utils/analyticsDynamics'

function paramsOf(result: BuildDynamicsParamsResult): DynamicsParams {
  if (result.kind !== 'params') {
    throw new Error(`ожидались параметры, получено: ${result.kind}`)
  }
  return result.params
}

function hintOf(result: BuildDynamicsParamsResult): string {
  return result.kind === 'hint' ? result.hint : ''
}

function errorOf(result: BuildDynamicsParamsResult): string {
  return result.kind === 'error' ? result.error : ''
}

function makeAttempt(overrides: Partial<DynamicsAttemptPoint> = {}): DynamicsAttemptPoint {
  return {
    attempt_id: 'attempt-1',
    series_key: 'student-1:informatics:5',
    student_id: 'student-1',
    username: 'Иван',
    assignment_id: 10,
    assignment_group_id: 3,
    group_name: 'Группа 1',
    test_template_id: 5,
    variant_title: 'Вариант 5',
    subject: 'informatics',
    mode: 'exam',
    attempt_number: 1,
    started_at: '2026-01-10T09:00:00',
    finished_at: '2026-01-10T10:00:00',
    is_finished: true,
    is_draft: false,
    status: 'finished',
    stat_eligible: true,
    execution_time_minutes: 60,
    score: 3,
    graded_max_score: 4,
    max_score: 5,
    raw_score_percent: 75,
    graded_count: 4,
    pending_count: 1,
    selected_by_rule: true,
    ...overrides
  }
}

function makeTask(overrides: Partial<DynamicsHeatmapTask> = {}): DynamicsHeatmapTask {
  return {
    key: 'informatics:5:task-1:1',
    subject: 'informatics',
    test_template_id: 5,
    variant_title: 'Вариант 5',
    task_id: 'task-1',
    position: 1,
    number: 1,
    max_points: 2,
    earned_points: 3,
    max_points_total: 5,
    raw_score_percent: 60,
    mastery_percent: 55,
    pending_count: 2,
    graded_count: 7,
    no_answer_count: 1,
    correct_count: 2,
    partial_count: 1,
    incorrect_count: 0,
    students_count: 3,
    attempts_count: 4,
    ...overrides
  }
}

function makeTimePoint(overrides: Partial<DynamicsGroupTimePoint> = {}): DynamicsGroupTimePoint {
  return {
    period_start: '2026-01-05',
    period_end: '2026-01-06',
    started: 3,
    completed: 2,
    trainer_drafts: 1,
    live: 0,
    stat_eligible: 3,
    completion_rate: 66.7,
    attempts: 2,
    scored_attempts: 2,
    students_count: 2,
    participants_count: 3,
    avg_score: 75.5,
    ...overrides
  }
}

function makeEmptyTimePoint(overrides: Partial<DynamicsGroupTimePoint> = {}): DynamicsGroupTimePoint {
  return makeTimePoint({
    period_start: '2026-01-06',
    period_end: '2026-01-07',
    started: 0,
    completed: 0,
    trainer_drafts: 0,
    live: 0,
    stat_eligible: 0,
    completion_rate: null,
    attempts: 0,
    scored_attempts: 0,
    students_count: 0,
    participants_count: 0,
    avg_score: null,
    ...overrides
  })
}

describe('динамика: серии попыток', () => {
  it('объединяет пересдачи одного варианта из разных назначений и сохраняет назначение', () => {
    const later = makeAttempt({
      attempt_id: 'attempt-2',
      assignment_id: 22,
      finished_at: '2026-01-12T12:00:00',
      raw_score_percent: 90
    })
    const earlier = makeAttempt({
      attempt_id: 'attempt-1',
      assignment_id: 11,
      finished_at: '2026-01-10T12:00:00',
      raw_score_percent: 40
    })

    const series = groupAttemptSeries([later, earlier])

    expect(series).toHaveLength(1)
    expect(series[0]!.series_key).toBe(dynamicsSeriesKey(earlier))
    expect(series[0]!.points.map(point => point.attempt_id)).toEqual(['attempt-1', 'attempt-2'])
    expect(series[0]!.points.map(point => point.assignment_id)).toEqual([11, 22])
  })

  it('строит ключ серии, если backend не прислал series_key', () => {
    const series = groupAttemptSeries([
      makeAttempt({ attempt_id: 'a-1', series_key: '' }),
      makeAttempt({ attempt_id: 'a-2', series_key: '', assignment_id: 11 })
    ])
    expect(series).toHaveLength(1)
    expect(series[0]!.series_key).toBe('student-1:informatics:5')
  })

  it('не сливает разные варианты и предметы в одну серию', () => {
    const first = makeAttempt({ attempt_id: 'a-1' })
    const secondVariant = makeAttempt({
      attempt_id: 'a-2',
      test_template_id: 6,
      variant_title: 'Вариант 6',
      series_key: 'student-1:informatics:6'
    })
    const otherSubject = makeAttempt({
      attempt_id: 'a-3',
      subject: 'history',
      series_key: 'student-1:history:5'
    })

    const series = groupAttemptSeries([first, secondVariant, otherSubject])

    expect(series).toHaveLength(3)
    expect(series.map(group => group.series_key).sort()).toEqual([
      dynamicsSeriesKey(first),
      dynamicsSeriesKey(secondVariant),
      dynamicsSeriesKey(otherSubject)
    ].sort())
  })

  it('подписывает серию учеником и вариантом', () => {
    const [series] = groupAttemptSeries([makeAttempt()])
    expect(seriesLabel(series!, true)).toBe('Иван · Вариант 5')
    expect(seriesLabel(series!, false)).toBe('Вариант 5')
  })

  it('сортирует таблицу попыток от свежих к старым', () => {
    const old = makeAttempt({ attempt_id: 'old', finished_at: '2026-01-01T10:00:00' })
    const fresh = makeAttempt({ attempt_id: 'fresh', finished_at: '2026-02-01T10:00:00' })
    expect(sortAttemptsNewestFirst([old, fresh]).map(point => point.attempt_id))
      .toEqual(['fresh', 'old'])
  })
})

describe('динамика: сериализация фильтров', () => {
  it('переводит фильтры в snake_case и не отправляет пустые значения', () => {
    expect(dynamicsQuery({
      subject: 'informatics',
      studentId: 'student-1',
      mode: 'control',
      attemptRule: 'all',
      dateFrom: '2026-01-01'
    })).toEqual({
      subject: 'informatics',
      student_id: 'student-1',
      mode: 'control',
      attempt_rule: 'all',
      date_from: '2026-01-01'
    })
  })

  it('не отправляет область и взаимоисключающие поля одновременно', () => {
    const groupQuery = dynamicsQuery({ subject: 'informatics', groupId: 3 })
    expect(groupQuery).toEqual({ subject: 'informatics', group_id: 3 })
    expect(groupQuery).not.toHaveProperty('student_id')
    expect(groupQuery).not.toHaveProperty('scope')

    const studentQuery = dynamicsQuery({ subject: 'informatics', studentId: 'student-1' })
    expect(studentQuery).not.toHaveProperty('group_id')
  })

  it('сохраняет вариант и назначение, если они выбраны', () => {
    const query = dynamicsQuery({
      subject: 'informatics',
      studentId: 'student-1',
      testTemplateId: 5,
      assignmentId: 11
    })
    expect(query.test_template_id).toBe(5)
    expect(query.assignment_id).toBe(11)
  })

  it('по умолчанию показывает все попытки в контроле и без тренажёра', () => {
    const filters = defaultDynamicsFilters()
    expect(filters.attemptRule).toBe('all')
    expect(filters.mode).toBe('control')
    expect(filters.periodGranularity).toBe('day')
  })

  it('строит параметры для ученика и группы без лишней области', () => {
    const base: DynamicsFilterState = {
      ...defaultDynamicsFilters(),
      subject: 'informatics',
      studentId: 'student-1'
    }
    const studentParams = paramsOf(buildDynamicsParams(base))
    expect(studentParams).toMatchObject({
      subject: 'informatics',
      studentId: 'student-1',
      mode: 'control',
      attemptRule: 'all'
    })
    expect(studentParams).not.toHaveProperty('groupId')
    expect(studentParams).not.toHaveProperty('scope')
    expect(studentParams).not.toHaveProperty('periodGranularity')

    const groupParams = paramsOf(buildDynamicsParams({
      ...base,
      scope: 'group',
      studentId: '',
      groupId: '3'
    }))
    expect(groupParams).toMatchObject({
      subject: 'informatics',
      groupId: 3,
      periodGranularity: 'day'
    })
    expect(groupParams).not.toHaveProperty('studentId')
  })

  it('передаёт period_granularity day/week только для группы', () => {
    const base: DynamicsFilterState = {
      ...defaultDynamicsFilters(),
      subject: 'informatics',
      scope: 'group',
      studentId: '',
      groupId: '3'
    }
    const dayParams = paramsOf(buildDynamicsParams({ ...base, periodGranularity: 'day' }))
    expect(dayParams).toMatchObject({ periodGranularity: 'day' })
    expect(dynamicsQuery(dayParams)).toMatchObject({
      group_id: 3,
      period_granularity: 'day'
    })

    const weekParams = paramsOf(buildDynamicsParams({ ...base, periodGranularity: 'week' }))
    expect(weekParams).toMatchObject({ periodGranularity: 'week' })
    expect(dynamicsQuery(weekParams)).toMatchObject({
      group_id: 3,
      period_granularity: 'week'
    })

    const studentParams = paramsOf(buildDynamicsParams({
      ...base,
      scope: 'student',
      groupId: '0',
      studentId: 'student-1',
      periodGranularity: 'week'
    }))
    expect(studentParams).not.toHaveProperty('periodGranularity')
    expect(dynamicsQuery(studentParams)).not.toHaveProperty('period_granularity')
  })

  it('сериализует day/week в snake_case и подписывает гранулярность', () => {
    expect(dynamicsQuery({
      subject: 'informatics',
      groupId: 3,
      periodGranularity: 'day'
    })).toEqual({
      subject: 'informatics',
      group_id: 3,
      period_granularity: 'day'
    })
    expect(dynamicsQuery({
      subject: 'informatics',
      groupId: 3,
      periodGranularity: 'week'
    })).toEqual({
      subject: 'informatics',
      group_id: 3,
      period_granularity: 'week'
    })
    expect(dynamicsGranularityLabel('day')).toBe('По дням')
    expect(dynamicsGranularityLabel('week')).toBe('По неделям')
  })

  it('не отправляет запрос без обязательного фильтра и объясняет причину', () => {
    expect(hintOf(buildDynamicsParams(defaultDynamicsFilters())))
      .toContain('Выберите предмет')
    expect(hintOf(buildDynamicsParams({ ...defaultDynamicsFilters(), subject: 'informatics' })))
      .toContain('Выберите ученика')
    expect(hintOf(buildDynamicsParams({
      ...defaultDynamicsFilters(),
      scope: 'group',
      subject: 'informatics'
    }))).toContain('Выберите группу')
  })

  it('deep-link на групповое назначение включает область «группа» и groupId', () => {
    const patch = dynamicsFiltersForAssignment({
      id: 11,
      subject: 'informatics',
      mode: 'exam',
      test_template_id: 5,
      group_id: 3,
      student_id: null
    }, 'history')

    expect(patch).toEqual({
      subject: 'informatics',
      mode: 'control',
      variantId: '5',
      scope: 'group',
      assignmentId: '11',
      groupId: '3',
      studentId: ''
    })

    const filters = { ...defaultDynamicsFilters(), ...patch }
    const built = paramsOf(buildDynamicsParams(filters))
    expect(built).toMatchObject({
      subject: 'informatics',
      groupId: 3,
      assignmentId: 11,
      testTemplateId: 5,
      mode: 'control'
    })
    expect(built).not.toHaveProperty('studentId')
  })

  it('deep-link на индивидуальное назначение включает область «ученик» и studentId', () => {
    const patch = dynamicsFiltersForAssignment({
      id: 12,
      subject: 'history',
      mode: 'trainer',
      test_template_id: 6,
      group_id: null,
      student_id: 'student-1'
    })

    expect(patch).toEqual({
      subject: 'history',
      mode: 'trainer',
      variantId: '6',
      scope: 'student',
      assignmentId: '12',
      groupId: '0',
      studentId: 'student-1'
    })

    const filters = { ...defaultDynamicsFilters(), scope: 'group' as const, groupId: '9' }
    Object.assign(filters, patch)
    const built = paramsOf(buildDynamicsParams(filters))
    expect(built).toMatchObject({
      subject: 'history',
      studentId: 'student-1',
      assignmentId: 12,
      testTemplateId: 6,
      mode: 'trainer'
    })
    expect(built).not.toHaveProperty('groupId')
  })

  it('не отправляет фильтр варианта и назначения для sentinel «Все»', () => {
    const params = paramsOf(buildDynamicsParams({
      ...defaultDynamicsFilters(),
      subject: 'informatics',
      studentId: 'student-1',
      variantId: DYNAMICS_ALL_OPTION,
      assignmentId: DYNAMICS_ALL_OPTION
    }))
    expect(params).not.toHaveProperty('testTemplateId')
    expect(params).not.toHaveProperty('assignmentId')
    const query = dynamicsQuery(params)
    expect(query).not.toHaveProperty('test_template_id')
    expect(query).not.toHaveProperty('assignment_id')
    expect(Object.values(query)).not.toContain('')
  })

  it('ловит перевёрнутый период', () => {
    const built = buildDynamicsParams({
      ...defaultDynamicsFilters(),
      subject: 'informatics',
      studentId: 'student-1',
      dateFrom: '2026-02-01',
      dateTo: '2026-01-01'
    })
    expect(built.kind).toBe('error')
    expect(errorOf(built)).toContain('Дата начала периода')
    expect(built).not.toHaveProperty('params')
  })
})

describe('динамика: знаменатель и pending', () => {
  it('показывает число учеников, попыток, серий и pending в подписи среза', () => {
    const caption = dynamicsSampleCaption('Группа 1', {
      attempts_count: 9,
      selected_attempts_count: 6,
      series_count: 4,
      students_count: 4,
      variants_count: 2,
      graded_observations: 21,
      pending_observations: 3
    })
    expect(caption).toContain('завершённых попыток: 9')
    const withCounts = dynamicsSampleCaption('Группа 1', {
      attempts_count: 9,
      selected_attempts_count: 6,
      series_count: 4,
      students_count: 4,
      variants_count: 2,
      graded_observations: 21,
      pending_observations: 3,
      finished_attempts_count: 7,
      trainer_draft_attempts_count: 2,
      live_attempts_count: 3,
      stat_eligible_attempts_count: 9
    })
    expect(withCounts).toContain('Группа 1')
    expect(withCounts).toContain('учеников: 4')
    expect(withCounts).toContain('точек в статистике: 9')
    expect(withCounts).toContain('завершённых попыток: 7')
    expect(withCounts).toContain('черновиков тренажёра: 2')
    expect(withCounts).toContain('не в зачёте: 3')
    expect(withCounts).toContain('учитывается в статистике: 9')
    expect(withCounts).not.toContain('live-only')
    expect(withCounts).not.toContain('stat-eligible')
    expect(withCounts).toContain('выбрано правилом: 6')
    expect(withCounts).toContain('серий: 4')
    expect(withCounts).toContain('на проверке: 3')
  })

  it('для групповой серии разделяет знаменатель среднего и участников', () => {
    const caption = groupSeriesCaption({
      test_template_id: 5,
      variant_title: 'Вариант 5',
      attempts_count: 5,
      students_count: 3,
      participants_count: 4,
      first_finished_at: '2026-01-10T10:00:00',
      last_finished_at: '2026-01-20T10:00:00',
      earned_points: 11,
      max_points_total: 16,
      raw_score_percent: 68.75,
      avg_student_raw_score_percent: 70.5,
      pending_count: 2,
      students: []
    })
    expect(caption).toContain('учеников с оценкой (знаменатель среднего балла): 3')
    expect(caption).toContain('участников: 4')
    expect(caption).toContain('11/16')
    expect(caption).toContain('на проверке: 2')
  })

  it('для области group_series показывает graded-учеников и всех участников', () => {
    const caption = groupSeriesScopeCaption({ students_count: 2, participants_count: 5 })
    expect(caption).toContain('учеников с оценкой (знаменатель среднего балла): 2')
    expect(caption).toContain('участников: 5')
    expect(groupSeriesScopeCaption(null)).toBe('')
  })

  it('держит pending вне сырого балла и mastery отдельно', () => {
    const task = makeTask()
    expect(heatmapCellText(task)).toBe('3/5 · 60%')
    expect(heatmapCellText(task)).not.toContain('mastery')
    expect(heatmapCellHint(task)).toContain('mastery: 55%')
    expect(heatmapCellHint(task)).toContain('на проверке: 2')
    expect(heatmapCellHint(task)).toContain('в знаменателе: 7')
  })

  it('поясняет отсутствие данных вместо нулевого процента', () => {
    const task = makeTask({ raw_score_percent: null, mastery_percent: null })
    expect(heatmapCellText(task)).toBe('3/5 · —')
    expect(heatmapCellTone(task)).toBe('text-muted')
    expect(heatmapCellText(undefined)).toBe('—')
  })
})

describe('динамика: тепловая карта по номерам', () => {
  it('не сливает одинаковые номера из разных вариантов и предметов', () => {
    const informatics = makeTask({ number: 5, task_id: 'task-5', key: 'informatics:5:task-5:1' })
    const otherVariant = makeTask({
      number: 5,
      task_id: 'task-5b',
      key: 'informatics:6:task-5b:1',
      test_template_id: 6,
      variant_title: 'Вариант 6'
    })
    const history = makeTask({
      number: 5,
      task_id: 'task-5',
      key: 'history:5:task-5:1',
      subject: 'history',
      variant_title: 'История 5'
    })

    expect(new Set([informatics, otherVariant, history].map(heatmapTaskKey)).size).toBe(3)
  })

  it('собирает ключ из полей, если backend не прислал key', () => {
    expect(heatmapTaskKey({
      key: '',
      subject: 'informatics',
      test_template_id: 5,
      task_id: 'task-1',
      position: 2
    })).toBe('informatics:5:task-1:2')
  })

  it('различает повтор задания в одном варианте по позиции', () => {
    const first = makeTask({ task_id: 'task-1', position: 1, key: 'informatics:5:task-1:1' })
    const second = makeTask({ task_id: 'task-1', position: 2, key: 'informatics:5:task-1:2' })
    expect(heatmapTaskKey(first)).not.toBe(heatmapTaskKey(second))
  })

  it('сортирует строки по варианту и позиции задания', () => {
    const later = makeTask({ position: 3, key: 'informatics:5:task-3:3', number: 3 })
    const first = makeTask({ position: 1, key: 'informatics:5:task-1:1', number: 1 })
    const otherVariant = makeTask({
      position: 1,
      key: 'informatics:6:task-1:1',
      test_template_id: 6,
      variant_title: 'Вариант 6'
    })

    expect(sortHeatmapTasks([later, first, otherVariant]).map(task => task.key)).toEqual([
      'informatics:5:task-1:1',
      'informatics:5:task-3:3',
      'informatics:6:task-1:1'
    ])
  })
})

describe('динамика: переходы только к реальным попыткам', () => {
  it('не даёт ссылку без настоящего attempt_id', () => {
    expect(attemptDrilldown(null)).toBeNull()
    expect(attemptDrilldown({ attempt_id: '' })).toBeNull()
    expect(attemptDrilldown({ attempt_id: 'null' })).toBeNull()
    expect(attemptDrilldown({ attempt_id: '   ' })).toBeNull()
  })

  it('возвращает реальный attempt_id', () => {
    expect(attemptDrilldown({ attempt_id: '5f0a1b2c' })).toBe('5f0a1b2c')
  })

  it('черновик тренажёра — реальная точка с подписью, но без длительности', () => {
    const draft = makeAttempt({
      attempt_id: 'draft-1',
      mode: 'trainer',
      finished_at: null,
      is_finished: false,
      is_draft: true,
      status: 'in_progress',
      stat_eligible: true,
      execution_time_minutes: 42
    })
    expect(dynamicsPointStatusLabel(draft)).toContain('Черновик тренажёра')
    expect(dynamicsPointStatusLabel(draft)).toContain('учтён в статистике')
    expect(dynamicsPointStatusColor(draft)).toBe('info')
    expect(dynamicsPointMoment(draft)).toBe(draft.started_at)
    expect(dynamicsPointDurationMinutes(draft)).toBeNull()
    // id остаётся настоящим: черновик тренажёра — сохранённая попытка.
    expect(attemptDrilldown(draft)).toBe('draft-1')
  })

  it('live-only точка exam/simulation не входит в статистику', () => {
    const live = makeAttempt({
      attempt_id: 'live-1',
      mode: 'exam',
      finished_at: null,
      is_finished: false,
      is_draft: true,
      status: 'in_progress',
      stat_eligible: false,
      execution_time_minutes: 10
    })
    expect(dynamicsPointStatusLabel(live)).toContain('не в зачёте')
    expect(dynamicsPointStatusLabel(live)).not.toContain('Live-only')
    expect(dynamicsPointStatusLabel(live)).not.toContain('stat-eligible')
    expect(dynamicsPointStatusColor(live)).toBe('warning')
    expect(dynamicsPointDurationMinutes(live)).toBeNull()
  })
})

describe('динамика: composable', () => {
  function makeResponse(overrides: Partial<DynamicsResponse> = {}): DynamicsResponse {
    return {
      context: {
        subject: 'informatics',
        test_template_id: null,
        variant_title: null,
        student_id: 'student-1',
        group_id: null,
        assignment_id: null,
        mode: 'control',
        modes: ['exam', 'simulation'],
        attempt_rule: 'all',
        period_granularity: 'day',
        date_from: null,
        date_to: null,
        series_key_format: 'student_id:subject:test_template_id'
      },
      period_granularity: 'day',
      denominator: {
        attempts_count: 1,
        selected_attempts_count: 1,
        series_count: 1,
        students_count: 1,
        variants_count: 1,
        graded_observations: 4,
        pending_observations: 1,
        periods_count: 1
      },
      attempts: [makeAttempt()],
      group_series: {
        key: 'student:student-1',
        title: 'Иван',
        metric: 'avg_student_raw_score_percent',
        attempts_count: 1,
        students_count: 1,
        participants_count: 2,
        series: []
      },
      group_time_series: [makeTimePoint()],
      task_heatmap: {
        key_format: 'subject:test_template_id:task_id:position',
        graded_observations: 4,
        pending_observations: 1,
        tasks: [makeTask()]
      },
      ...overrides
    }
  }

  it('не вызывает API, пока не выбран ученик', async () => {
    const dynamics = vi.fn()
    const state = useAnalyticsDynamics({ api: { dynamics } })
    state.filters.subject = 'informatics'
    await flushPromises()
    expect(dynamics).not.toHaveBeenCalled()
    expect(state.hintMessage.value).toContain('Выберите ученика')
    expect(state.data.value).toBeNull()
  })

  it('загружает срез и отдаёт данные компоненту', async () => {
    const response = makeResponse()
    const dynamics = vi.fn(async (_params: DynamicsParams) => response)
    const state = useAnalyticsDynamics({ api: { dynamics } })
    state.filters.subject = 'informatics'
    state.filters.studentId = 'student-1'
    await flushPromises()

    expect(dynamics).toHaveBeenCalledWith(expect.objectContaining({
      subject: 'informatics',
      studentId: 'student-1',
      attemptRule: 'all',
      mode: 'control'
    }))
    expect(dynamics.mock.calls[0]![0]).not.toHaveProperty('periodGranularity')
    expect(state.data.value?.attempts).toHaveLength(1)
    expect(state.errorMessage.value).toBe('')
    expect(state.hintMessage.value).toBe('')
  })

  it('передаёт periodGranularity только для группы и перезапрашивает при day/week', async () => {
    const dynamics = vi.fn(async (_params: DynamicsParams) => makeResponse())
    const state = useAnalyticsDynamics({ api: { dynamics } })
    state.filters.scope = 'group'
    state.filters.subject = 'informatics'
    state.filters.groupId = '3'
    await flushPromises()

    expect(dynamics).toHaveBeenCalledTimes(1)
    expect(dynamics.mock.calls[0]![0]).toMatchObject({
      groupId: 3,
      periodGranularity: 'day'
    })

    state.filters.periodGranularity = 'week'
    await flushPromises()

    expect(dynamics).toHaveBeenCalledTimes(2)
    expect(dynamics.mock.calls[1]![0]).toMatchObject({
      groupId: 3,
      periodGranularity: 'week'
    })
  })

  it('показывает ошибку и сохраняет данные при неудачном фоновом обновлении', async () => {
    let fail = false
    const dynamics = vi.fn(async () => {
      if (fail) {
        throw { data: { detail: 'Сервис недоступен' } }
      }
      return makeResponse()
    })
    const state = useAnalyticsDynamics({ api: { dynamics } })
    state.filters.subject = 'informatics'
    state.filters.studentId = 'student-1'
    await flushPromises()
    expect(state.data.value).not.toBeNull()

    fail = true
    await state.load(true)
    await nextTick()

    expect(state.refreshErrorMessage.value).toContain('Сервис недоступен')
    expect(state.errorMessage.value).toBe('')
    expect(state.data.value).not.toBeNull()
  })

  it('сбрасывает фильтры к значениям по умолчанию', async () => {
    const state = useAnalyticsDynamics({ api: { dynamics: vi.fn() } })
    state.filters.scope = 'group'
    state.filters.subject = 'informatics'
    state.filters.groupId = '2'
    state.resetFilters()
    await nextTick()
    expect(state.filters.scope).toBe('student')
    expect(state.filters.subject).toBe('')
    expect(state.filters.groupId).toBe('0')
  })
})

describe('динамика группы по периодам', () => {
  it('подписывает дату дня и неделю UTC', () => {
    expect(periodStartLabel('2026-01-05')).toBe('05.01.2026')
    expect(periodStartLabel('2026-01-05T00:00:00')).toBe('05.01.2026')
    expect(periodStartLabel('')).toBe('—')
    expect(groupTimePeriodLabel(makeTimePoint(), 'day')).toBe('05.01.2026')
    expect(groupTimePeriodLabel(makeTimePoint(), 'week')).toBe('Неделя с 05.01.2026')
  })

  it('явно отдаёт значения и знаменатели заполненного периода', () => {
    const point = makeTimePoint()
    expect(groupTimePointIsEmpty(point)).toBe(false)
    const display = groupTimePointDisplay(point, 'day')
    expect(display).toEqual({
      key: '2026-01-05',
      periodLabel: '05.01.2026',
      attemptsText: '2',
      studentsText: '2',
      participantsText: '3',
      avgScoreText: '75,5%',
      completionRateText: '66,7%',
      completionFractionText: '2/3',
      trainerDraftsText: '1',
      liveText: '0',
      statEligibleText: '3',
      isEmpty: false
    })
  })

  it('корректно показывает пустой период без нулевого процента', () => {
    const empty = makeEmptyTimePoint()
    expect(groupTimePointIsEmpty(empty)).toBe(true)
    const display = groupTimePointDisplay(empty, 'week')
    expect(display).toEqual({
      key: '2026-01-06',
      periodLabel: 'Неделя с 06.01.2026',
      attemptsText: '0',
      studentsText: '0',
      participantsText: '0',
      avgScoreText: '—',
      completionRateText: '—',
      completionFractionText: '0/0',
      trainerDraftsText: '0',
      liveText: '0',
      statEligibleText: '0',
      isEmpty: true
    })
  })

  it('показывает 0% completion_rate, если попытки начаты, но не завершены', () => {
    const point = makeTimePoint({
      started: 2,
      completed: 0,
      trainer_drafts: 0,
      live: 2,
      stat_eligible: 0,
      completion_rate: 0,
      attempts: 0,
      scored_attempts: 0,
      students_count: 0,
      participants_count: 1,
      avg_score: null
    })
    expect(groupTimePointIsEmpty(point)).toBe(false)
    const display = groupTimePointDisplay(point, 'day')
    expect(display.avgScoreText).toBe('—')
    expect(display.completionRateText).toBe('0%')
    expect(display.completionFractionText).toBe('0/2')
    expect(display.studentsText).toBe('0')
    expect(display.participantsText).toBe('1')
  })

  it('собирает подпись с числом периодов, пустых и формулами знаменателей', () => {
    const caption = groupTimeSeriesCaption(
      [makeTimePoint(), makeEmptyTimePoint()],
      'week'
    )
    expect(caption).toContain('Периоды: 2 (По неделям UTC)')
    expect(caption).toContain('пустых периодов: 1')
    expect(caption).toContain('доля завершённых: физически завершённые / начатые × 100')
    expect(caption).toContain('черновики тренажёра — учитываются в статистике')
    expect(caption).toContain('новые попытки, не в зачёте — незавершённые проверочные')
    expect(caption).toContain('учитывается в статистике = завершённые попытки + черновики тренажёра')
    expect(caption).not.toContain('live-only')
    expect(caption).not.toContain('stat-eligible')
    expect(caption).not.toContain('stat_eligible')
    expect(caption).not.toContain('trainer_drafts')
    expect(caption).toContain('средний балл — среднее по ученикам')
    expect(caption).toContain('знаменатель среднего балла — ученики с оценёнными попытками периода')
    expect(caption).toContain('участники — все участники периода')
  })
})

const groupTimeStubs = {
  UCollapsible: { template: '<div class="u-collapsible"><slot /><slot name="content" /></div>' },
  AnalyticsSortControl: { props: ['modelValue', 'options'], template: '<select class="sort-control" />' },
  UCard: {
    props: ['title'],
    template: '<div class="u-card"><slot name="header" /><div class="u-content"><slot /></div></div>'
  },
  AnalyticsChartCard: {
    props: ['title', 'subtitle'],
    template: '<div class="chart-card"><h3>{{ title }}</h3><p>{{ subtitle }}</p><slot /></div>'
  },
  AnalyticsLineChart: {
    props: ['data', 'options', 'height'],
    template: '<div class="line-chart-stub">{{ data.datasets.map(d => d.label).join("|") }}</div>'
  },
  AnalyticsBarChart: {
    props: ['data', 'options', 'height'],
    template: '<div class="bar-chart-stub">{{ data.labels.join("|") }}</div>'
  }
}

describe('групповая time-series: рендер', () => {
  it('показывает периоды, значения, знаменатели и пустой период', () => {
    const wrapper = mount(GroupTimeSeries, {
      props: {
        points: [
          makeTimePoint(),
          makeEmptyTimePoint()
        ],
        granularity: 'day' satisfies DynamicsPeriodGranularity
      },
      global: { stubs: groupTimeStubs }
    })

    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0]!.text()).toContain('05.01.2026')
    expect(rows[0]!.text()).toContain('75,5%')
    expect(rows[0]!.text()).toContain('66,7%')
    expect(rows[0]!.text()).toContain('2/3')
    expect(rows[0]!.text()).toContain('2')
    expect(rows[0]!.text()).toContain('3')
    expect(wrapper.text()).toContain('Ученики с оценкой (среднее)')
    expect(wrapper.text()).toContain('Участники')
    expect(wrapper.text()).toContain('Завершено (физ.) / начато')
    expect(wrapper.text()).toContain('Черновики тренажёра')
    expect(wrapper.text()).toContain('Новая попытка, не в зачёте')
    expect(wrapper.text()).toContain('Учитывается в статистике')
    expect(wrapper.text()).toContain('знаменатель среднего балла — ученики с оценёнными попытками периода')
    const ruleAttemptsHeader = wrapper.findAll('th').find(th => th.text().includes('Попыток (правило)'))
    expect(ruleAttemptsHeader?.attributes('title')).toContain('Учитываемые в статистике попытки (завершённые попытки и черновики тренажёра)')
    expect(rows[1]!.text()).toContain('06.01.2026')
    expect(rows[1]!.text()).toContain('пустой период')
    expect(rows[1]!.text()).toContain('0/0')
    expect(rows[1]!.text()).toContain('—')
    expect(rows[1]!.attributes('data-empty')).toBe('true')

    expect(wrapper.find('.line-chart-stub').text())
      .toContain('Средний балл (ученики с оценкой, учитывается в статистике), %|Доля завершённых (физически завершённые / начатые), %')
    expect(wrapper.find('.bar-chart-stub').text())
      .toBe('05.01.2026|06.01.2026')
    expect(wrapper.text()).toContain('пустых периодов: 1')
  })

  it('показывает пустое состояние без периодов и без линии при пустых значениях', () => {
    const emptyWrapper = mount(GroupTimeSeries, {
      props: {
        points: [],
        granularity: 'week'
      },
      global: { stubs: groupTimeStubs }
    })
    expect(emptyWrapper.text()).toContain('За выбранный период данных нет.')

    const emptyPeriodsWrapper = mount(GroupTimeSeries, {
      props: {
        points: [makeEmptyTimePoint()],
        granularity: 'week'
      },
      global: { stubs: groupTimeStubs }
    })
    expect(emptyPeriodsWrapper.find('.line-chart-stub').exists()).toBe(false)
    expect(emptyPeriodsWrapper.text()).toContain('За выбранный период данных нет.')
    expect(emptyPeriodsWrapper.text()).toContain('Неделя с 06.01.2026')
  })
})

describe('тепловая карта: рендер', () => {
  it('показывает отдельные строки вариантов, mastery и pending', () => {
    const wrapper = mount(TaskHeatmap, {
      props: {
        tasks: [
          makeTask({ number: 5, key: 'informatics:5:task-5:1' }),
          makeTask({
            number: 5,
            key: 'informatics:6:task-5b:1',
            test_template_id: 6,
            variant_title: 'Вариант 6',
            task_id: 'task-5b'
          })
        ]
      }
    })

    const rows = wrapper.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(wrapper.text()).toContain('Вариант 5')
    expect(wrapper.text()).toContain('Вариант 6')
    expect(wrapper.text()).toContain('3/5 · 60%')
    expect(wrapper.text()).toContain('mastery: 55%')
    expect(wrapper.text()).toContain('2')
  })

  it('показывает пустое состояние без заданий', () => {
    const wrapper = mount(TaskHeatmap, { props: { tasks: [] } })
    expect(wrapper.text()).toContain('Нет данных по номерам заданий')
  })
})

const dynamicsStubs = {
  UCard: { template: '<div class="u-card"><slot name="header" /><slot /></div>' },
  UCollapsible: { template: '<div class="u-collapsible"><slot /><slot name="content" /></div>' },
  AnalyticsSortControl: { props: ['modelValue', 'options'], template: '<select class="sort-control" />' },
  UButton: { props: ['label'], template: '<button>{{ label }}</button>' },
  UFormField: { props: ['label'], template: '<div class="u-form-field">{{ label }}<slot /></div>' },
  USelectMenu: { props: ['modelValue', 'items'], template: '<div class="u-select" />' },
  UAlert: { props: ['description'], template: '<div class="u-alert">{{ description }}</div>' },
  UBadge: { props: ['label'], template: '<span class="u-badge">{{ label }}</span>' },
  UIcon: { template: '<i />' },
  AnalyticsChartCard: {
    props: ['title', 'subtitle'],
    template: '<div class="chart-card"><h3>{{ title }}</h3><p>{{ subtitle }}</p><slot /></div>'
  },
  AnalyticsLineChart: { props: ['data', 'options', 'height'], template: '<div class="line-chart-stub" />' },
  AnalyticsGroupTimeSeries: { template: '<div />' },
  AnalyticsTaskHeatmap: { template: '<div />' }
}

function makeAssignment(overrides: Record<string, unknown> = {}) {
  return {
    id: 11,
    created_at: '2026-01-01T10:00:00',
    test_template_id: 5,
    variant_title: 'Вариант 5',
    group_id: null,
    group_name: null,
    student_id: null,
    student_username: null,
    assigned_by: 'teacher-1',
    start_time: null,
    deadline: null,
    max_attempts: null,
    show_answers: true,
    show_solution: false,
    solution_from_attempt: 1,
    show_review: true,
    allow_resubmit_part2: false,
    mode: 'exam',
    show_intro: true,
    subject: 'informatics',
    ...overrides
  }
}

describe('динамика: доступность назначений по цели среза', () => {
  it('для группы допускает только назначения этой группы', () => {
    const group3 = { group_id: 3, student_id: null }
    const group4 = { group_id: 4, student_id: null }
    const personal = { group_id: null, student_id: 'student-1' }

    expect(dynamicsAssignmentTargetApplies(group3, 'group', '3', '')).toBe(true)
    expect(dynamicsAssignmentTargetApplies(group4, 'group', '3', '')).toBe(false)
    expect(dynamicsAssignmentTargetApplies(personal, 'group', '3', '')).toBe(false)
    expect(dynamicsAssignmentTargetApplies(group3, 'group', '0', '')).toBe(false)
  })

  it('для ученика допускает только его индивидуальные назначения', () => {
    const own = { group_id: null, student_id: 'student-1' }
    const other = { group_id: null, student_id: 'student-2' }
    const group = { group_id: 3, student_id: null }

    expect(dynamicsAssignmentTargetApplies(own, 'student', '0', 'student-1')).toBe(true)
    expect(dynamicsAssignmentTargetApplies(own, 'student', '0', 'student-2')).toBe(false)
    expect(dynamicsAssignmentTargetApplies(other, 'student', '0', 'student-1')).toBe(false)
    expect(dynamicsAssignmentTargetApplies(group, 'student', '0', 'student-1')).toBe(false)
    expect(dynamicsAssignmentTargetApplies(own, 'student', '0', '')).toBe(false)
  })
})

describe('динамика: deep-link по назначению', () => {
  it('для группового назначения выбирает область «группа» и загружает срез', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [{ id: 3, name: 'Группа 3' } as never],
        assignments: [makeAssignment({ group_id: 3, group_name: 'Группа 3' }) as never],
        students: [],
        initialAssignmentId: 11
      },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    expect(request).toHaveBeenCalled()
    const url = request.mock.calls[0]![0] as string
    expect(url).toBe('/api/v1/analytics/dynamics')
    const options = request.mock.calls[0]![1] as { query: Record<string, string | number> }
    expect(options.query).toMatchObject({
      subject: 'informatics',
      group_id: 3,
      assignment_id: 11,
      test_template_id: 5,
      mode: 'control'
    })
    expect(options.query).not.toHaveProperty('student_id')
    expect(wrapper.text()).not.toContain('Выберите ученика')
    vi.unstubAllGlobals()
  })

  it('в агрегате группы разделяет учеников с оценкой и всех участников', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [],
      group_series: {
        key: 'group:3',
        title: 'Группа 3',
        metric: 'avg_student_raw_score_percent',
        attempts_count: 1,
        students_count: 1,
        participants_count: 2,
        series: [{
          test_template_id: 5,
          variant_title: 'Вариант 5',
          attempts_count: 1,
          students_count: 1,
          participants_count: 2,
          first_finished_at: '2026-01-10T10:00:00',
          last_finished_at: '2026-01-10T10:00:00',
          earned_points: 4,
          max_points_total: 4,
          raw_score_percent: 100,
          avg_student_raw_score_percent: 100,
          pending_count: 1,
          students: []
        }]
      },
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [{ id: 3, name: 'Группа 3' } as never],
        assignments: [makeAssignment({ group_id: 3, group_name: 'Группа 3' }) as never],
        students: [],
        initialAssignmentId: 11
      },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    const aggregate = wrapper.find('[data-testid="dynamics-group-aggregate"]')
    expect(aggregate.exists()).toBe(true)
    expect(aggregate.text()).toContain('Ученики с оценкой (среднее)')
    expect(aggregate.text()).toContain('Участники')
    // Состав выборки вынесен в закрытый блок «Как рассчитаны показатели».
    expect(wrapper.text()).toContain('учеников с оценкой (знаменатель среднего балла): 1')
    expect(wrapper.text()).toContain('участников: 2')
    const cells = aggregate.findAll('tbody tr td').map(cell => cell.text())
    expect(cells[0]).toBe('1')
    expect(cells[1]).toBe('2')
    vi.unstubAllGlobals()
  })

  it('показывает trainer-черновик в таблице попыток с подписью и без длительности', async () => {
    const draft = makeAttempt({
      attempt_id: 'draft-1',
      mode: 'trainer',
      finished_at: null,
      started_at: '2026-01-11T09:00:00',
      is_finished: false,
      is_draft: true,
      status: 'in_progress',
      stat_eligible: true,
      execution_time_minutes: 30
    })
    const request = vi.fn(async () => ({
      context: {
        subject: 'informatics',
        test_template_id: 5,
        variant_title: 'Вариант 5',
        student_id: 'student-1',
        group_id: null,
        assignment_id: 12,
        mode: 'trainer',
        modes: ['trainer'],
        attempt_rule: 'all',
        period_granularity: 'day',
        date_from: null,
        date_to: null,
        series_key_format: 'student_id:subject:test_template_id'
      },
      period_granularity: 'day',
      denominator: {
        attempts_count: 1,
        finished_attempts_count: 0,
        trainer_draft_attempts_count: 1,
        live_attempts_count: 0,
        stat_eligible_attempts_count: 1,
        selected_attempts_count: 1,
        series_count: 1,
        students_count: 1,
        variants_count: 1,
        graded_observations: 1,
        pending_observations: 0,
        periods_count: 1
      },
      attempts: [draft],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [],
        assignments: [makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan', mode: 'trainer' }) as never],
        students: [{ student_id: 'student-1', username: 'ivan' }],
        initialAssignmentId: 12
      },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('Черновик тренажёра (учтён в статистике)')
    expect(text).toContain('черновиков тренажёра: 1')
    expect(text).toContain('Одна точка — одна учитываемая в статистике попытка (завершённые попытки и черновики тренажёра)')
    const draftCaption = wrapper.find('caption.sr-only')
    expect(draftCaption.text()).toContain('черновики тренажёра')
    expect(draftCaption.text()).toContain('с переходом в разбор')
    const rows = wrapper.findAll('tbody tr')
    const draftRow = rows.find(row => row.text().includes('Черновик тренажёра'))
    expect(draftRow).toBeTruthy()
    expect(draftRow!.text()).toContain('—')
    expect(draftRow!.text()).not.toContain('30')
    vi.unstubAllGlobals()
  })

  it('в контрольном режиме подписи stat-eligible не обещают черновики тренажёра, а sr-only caption — только завершённые', async () => {
    const request = vi.fn(async () => ({
      context: {
        subject: 'informatics',
        test_template_id: 5,
        variant_title: 'Вариант 5',
        student_id: 'student-1',
        group_id: null,
        assignment_id: 11,
        mode: 'control',
        modes: ['exam', 'simulation'],
        attempt_rule: 'all',
        period_granularity: 'day',
        date_from: null,
        date_to: null,
        series_key_format: 'student_id:subject:test_template_id'
      },
      period_granularity: 'day',
      denominator: {
        attempts_count: 1,
        finished_attempts_count: 1,
        trainer_draft_attempts_count: 0,
        live_attempts_count: 0,
        stat_eligible_attempts_count: 1,
        selected_attempts_count: 1,
        series_count: 1,
        students_count: 1,
        variants_count: 1,
        graded_observations: 1,
        pending_observations: 0,
        periods_count: 1
      },
      attempts: [makeAttempt()],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [],
        assignments: [makeAssignment({ id: 11, group_id: 3, group_name: 'Группа 3', mode: 'exam' }) as never],
        students: [{ student_id: 'student-1', username: 'ivan' }],
        initialAssignmentId: 11
      },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    const text = wrapper.text()
    expect(text).toContain('Одна точка — одна учитываемая в статистике попытка (завершённые попытки);')
    expect(text).not.toContain('Одна точка — одна учитываемая в статистике попытка (завершённые попытки и черновики тренажёра)')
    const caption = wrapper.find('caption.sr-only')
    expect(caption.text()).toBe('Завершённые попытки среза динамики с переходом в разбор.')
    expect(caption.text()).not.toContain('черновики тренажёра')
    vi.unstubAllGlobals()
  })

  it('для индивидуального назначения выбирает область «ученик» и studentId', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [],
        assignments: [makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' }) as never],
        students: [{ student_id: 'student-1', username: 'ivan' }],
        initialAssignmentId: 12
      },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    expect(request).toHaveBeenCalled()
    const options = request.mock.calls[0]![1] as { query: Record<string, string | number> }
    expect(options.query).toMatchObject({
      subject: 'informatics',
      student_id: 'student-1',
      assignment_id: 12,
      test_template_id: 5
    })
    expect(options.query).not.toHaveProperty('group_id')
    expect(wrapper.text()).not.toContain('Выберите ученика')
    vi.unstubAllGlobals()
  })
})

describe('динамика: назначения фильтруются по цели и сбрасываются', () => {
  const selectStub = {
    props: ['modelValue', 'items'],
    emits: ['update:modelValue'],
    template: `
      <select :value="modelValue" @change="$emit('update:modelValue', $event.target.value)">
        <option v-for="item in items" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
    `
  }

  function lastRequestQuery(request: ReturnType<typeof vi.fn>): Record<string, string | number> {
    const call = request.mock.calls[request.mock.calls.length - 1]!
    return (call[1] as { query: Record<string, string | number> }).query
  }

  it('сбрасывает assignmentId синхронно при смене группы, области и ученика', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [
          { id: 3, name: 'Группа 3' } as never,
          { id: 4, name: 'Группа 4' } as never
        ],
        assignments: [
          makeAssignment({ id: 11, group_id: 3, group_name: 'Группа 3' }),
          makeAssignment({ id: 21, group_id: 4, group_name: 'Группа 4' }),
          makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' }),
          makeAssignment({ id: 13, student_id: 'student-2', student_username: 'petr' })
        ] as never,
        students: [
          { student_id: 'student-1', username: 'ivan' },
          { student_id: 'student-2', username: 'petr' }
        ],
        initialAssignmentId: 11
      },
      global: { stubs: { ...dynamicsStubs, USelectMenu: selectStub } }
    })
    await flushPromises()

    function fieldSelect(label: string) {
      const field = wrapper.findAll('.u-form-field').find(item => item.text().includes(label))
      expect(field, `поле «${label}»`).toBeTruthy()
      return field!.find('select')
    }

    function assignmentOptionValues(): string[] {
      return fieldSelect('Назначение').findAll('option').map(option => (option.element as HTMLOptionElement).value)
    }

    expect(lastRequestQuery(request)).toMatchObject({
      subject: 'informatics',
      group_id: 3,
      assignment_id: 11
    })
    expect(assignmentOptionValues()).toEqual([DYNAMICS_ALL_OPTION, '11'])

    // Смена группы синхронно очищает назначение и не отправляет чужое назначение.
    await fieldSelect('Группа').setValue('4')
    await flushPromises()
    const groupQuery = lastRequestQuery(request)
    expect(groupQuery).toMatchObject({ subject: 'informatics', group_id: 4 })
    expect(groupQuery).not.toHaveProperty('assignment_id')
    expect(assignmentOptionValues()).toEqual([DYNAMICS_ALL_OPTION, '21'])

    await fieldSelect('Назначение').setValue('21')
    await flushPromises()
    expect(lastRequestQuery(request)).toMatchObject({ group_id: 4, assignment_id: 21 })

    // Переход в область «ученик» очищает групповое назначение.
    const studentScopeButton = wrapper.findAll('button').find(button => button.text() === 'Ученик')!
    await studentScopeButton.trigger('click')
    await flushPromises()
    await fieldSelect('Ученик').setValue('student-1')
    await flushPromises()
    const studentQuery = lastRequestQuery(request)
    expect(studentQuery).toMatchObject({ subject: 'informatics', student_id: 'student-1' })
    expect(studentQuery).not.toHaveProperty('assignment_id')
    expect(studentQuery).not.toHaveProperty('group_id')
    expect(assignmentOptionValues()).toEqual([DYNAMICS_ALL_OPTION, '12'])

    await fieldSelect('Назначение').setValue('12')
    await flushPromises()
    expect(lastRequestQuery(request)).toMatchObject({ student_id: 'student-1', assignment_id: 12 })

    // Смена ученика очищает назначение предыдущего ученика.
    await fieldSelect('Ученик').setValue('student-2')
    await flushPromises()
    const nextStudentQuery = lastRequestQuery(request)
    expect(nextStudentQuery).toMatchObject({ subject: 'informatics', student_id: 'student-2' })
    expect(nextStudentQuery).not.toHaveProperty('assignment_id')
    expect(assignmentOptionValues()).toEqual([DYNAMICS_ALL_OPTION, '13'])
    vi.unstubAllGlobals()
  })
})

describe('динамика: активация, фильтры по умолчанию и сброс', () => {
  function makeDynamicsResponse() {
    return {
      context: {
        subject: 'informatics',
        test_template_id: 5,
        variant_title: 'Вариант 5',
        student_id: 'student-1',
        group_id: null,
        assignment_id: 12,
        mode: 'control',
        modes: ['exam', 'simulation'],
        attempt_rule: 'all',
        period_granularity: 'day',
        date_from: null,
        date_to: null,
        series_key_format: 'student_id:subject:test_template_id'
      },
      period_granularity: 'day',
      denominator: {
        attempts_count: 1,
        finished_attempts_count: 1,
        trainer_draft_attempts_count: 0,
        live_attempts_count: 0,
        stat_eligible_attempts_count: 1,
        selected_attempts_count: 1,
        series_count: 1,
        students_count: 1,
        variants_count: 1,
        graded_observations: 1,
        pending_observations: 0,
        periods_count: 1
      },
      attempts: [makeAttempt({ assignment_id: 12, student_id: 'student-1' })],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }
  }

  const baseProps = {
    subjects: [
      { code: 'informatics', name: 'Информатика' } as never,
      { code: 'history', name: 'История' } as never
    ],
    groups: [],
    assignments: [makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' }) as never],
    students: [{ student_id: 'student-1', username: 'ivan' }]
  }

  it('при remount с заполненными фильтрами загружает данные, а не показывает пустой hint', async () => {
    const request = vi.fn(async () => makeDynamicsResponse())
    vi.stubGlobal('useApi', () => ({ request }))
    const filters = reactive<DynamicsFilterState>({
      ...defaultDynamicsFilters(),
      subject: 'informatics',
      studentId: 'student-1'
    })

    const first = mount(Dynamics, {
      props: { ...baseProps, filters },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(1)
    expect(first.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    first.unmount()

    const second = mount(Dynamics, {
      props: { ...baseProps, filters },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(2)
    expect(second.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    expect(second.text()).not.toContain('За выбранный период данных нет.')
    vi.unstubAllGlobals()
  })

  it('авто-выбор первого предмета становится applied default и не дублирует запрос', async () => {
    const request = vi.fn(async () => makeDynamicsResponse())
    vi.stubGlobal('useApi', () => ({ request }))
    const filters = reactive<DynamicsFilterState>({
      ...defaultDynamicsFilters(),
      studentId: 'student-1'
    })

    const wrapper = mount(Dynamics, {
      props: { ...baseProps, filters },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    expect(filters.subject).toBe('informatics')
    expect(request).toHaveBeenCalledTimes(1)
    expect((request.mock.calls[0]![1] as { query: Record<string, string | number> }).query)
      .toMatchObject({ subject: 'informatics', student_id: 'student-1' })
    expect(wrapper.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    vi.unstubAllGlobals()
  })

  it('Reset возвращает первый предмет, а Apply с пустым предметом подставляет его', async () => {
    const request = vi.fn(async () => makeDynamicsResponse())
    vi.stubGlobal('useApi', () => ({ request }))
    const filters = reactive<DynamicsFilterState>({
      ...defaultDynamicsFilters(),
      studentId: 'student-1'
    })

    const wrapper = mount(Dynamics, {
      props: { ...baseProps, filters },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(filters.subject).toBe('informatics')

    filters.subject = 'history'
    await flushPromises()
    expect((request.mock.calls[request.mock.calls.length - 1]![1] as { query: Record<string, string | number> }).query)
      .toMatchObject({ subject: 'history' })

    const resetButton = wrapper.findAll('button').find(button => button.text().includes('Сбросить фильтры'))
    expect(resetButton).toBeTruthy()
    await resetButton!.trigger('click')
    await flushPromises()
    expect(filters.subject).toBe('informatics')

    const applyFilters = wrapper.vm.applyFilters as (next: DynamicsFilterState) => void
    applyFilters({
      ...defaultDynamicsFilters(),
      subject: '',
      studentId: 'student-1'
    })
    await flushPromises()

    expect(filters.subject).toBe('informatics')
    expect(wrapper.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    vi.unstubAllGlobals()
  })

  it('при remount с применёнными пользователем фильтрами deep-link не перезаписывает их и не дублирует запрос', async () => {
    const request = vi.fn(async () => makeDynamicsResponse())
    vi.stubGlobal('useApi', () => ({ request }))
    const filters = reactive<DynamicsFilterState>(defaultDynamicsFilters())

    const first = mount(Dynamics, {
      props: { ...baseProps, filters, initialAssignmentId: 12 },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(1)
    expect(filters.assignmentId).toBe('12')
    expect(filters.subject).toBe('informatics')

    // Пользователь применяет другой срез через тот же applyFilters, что и drawer страницы.
    const applyFilters = first.vm.applyFilters as (next: DynamicsFilterState) => void
    applyFilters({
      ...defaultDynamicsFilters(),
      subject: 'history',
      studentId: 'student-1'
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(2)
    expect(filters.subject).toBe('history')
    expect(filters.assignmentId).toBe('')
    first.unmount()

    const second = mount(Dynamics, {
      props: { ...baseProps, filters, initialAssignmentId: 12 },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()

    // Remount: только immediate-загрузка уже применённых фильтров, без повторного deep-link.
    expect(request).toHaveBeenCalledTimes(3)
    expect(filters.subject).toBe('history')
    expect(filters.studentId).toBe('student-1')
    expect(filters.assignmentId).toBe('')
    const lastQuery = (request.mock.calls[request.mock.calls.length - 1]![1] as {
      query: Record<string, string | number>
    }).query
    expect(lastQuery).toMatchObject({ subject: 'history', student_id: 'student-1' })
    expect(lastQuery).not.toHaveProperty('assignment_id')
    expect(second.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    vi.unstubAllGlobals()
  })

  it('deep-link с уже применёнными фильтрами назначения при remount загружается один раз за mount', async () => {
    const request = vi.fn(async () => makeDynamicsResponse())
    vi.stubGlobal('useApi', () => ({ request }))
    const assignment = makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' })
    const filters = reactive<DynamicsFilterState>({
      ...defaultDynamicsFilters(),
      ...dynamicsFiltersForAssignment(assignment, '')
    })

    const first = mount(Dynamics, {
      props: { ...baseProps, filters, initialAssignmentId: 12 },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(1)
    expect((request.mock.calls[0]![1] as { query: Record<string, string | number> }).query)
      .toMatchObject({ subject: 'informatics', student_id: 'student-1', assignment_id: 12 })
    first.unmount()

    const second = mount(Dynamics, {
      props: { ...baseProps, filters, initialAssignmentId: 12 },
      global: { stubs: dynamicsStubs }
    })
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(2)
    expect(filters.assignmentId).toBe('12')
    expect(filters.subject).toBe('informatics')
    expect(second.text()).not.toContain('Выберите предмет: динамика считается в рамках одного предмета')
    vi.unstubAllGlobals()
  })
})

describe('динамика: регрессия USelectMenu без пустых значений', () => {
  const selectStub = {
    props: ['modelValue', 'items'],
    emits: ['update:modelValue'],
    template: `
      <select class="uselect-stub" :value="modelValue" @change="$emit('update:modelValue', $event.target.value)">
        <option v-for="item in items" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
    `
  }

  it('все option values непустые, а «Все» не добавляет фильтр в запрос', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [{ id: 3, name: 'Группа 3' } as never],
        assignments: [makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' }) as never],
        students: [{ student_id: 'student-1', username: 'ivan' }],
        initialAssignmentId: 12
      },
      global: { stubs: { ...dynamicsStubs, USelectMenu: selectStub } }
    })
    await flushPromises()

    const selectValues = wrapper.findAll('.uselect-stub').flatMap(select =>
      select.findAll('option').map(option => (option.element as HTMLOptionElement).value)
    )
    expect(selectValues.length).toBeGreaterThan(0)
    expect(selectValues.every(value => value !== '')).toBe(true)

    const fieldSelect = (label: string) => {
      const field = wrapper.findAll('.u-form-field').find(item => item.text().includes(label))
      expect(field, `поле «${label}»`).toBeTruthy()
      return field!.find('.uselect-stub')
    }

    await fieldSelect('Назначение').setValue(DYNAMICS_ALL_OPTION)
    await flushPromises()
    let query = (request.mock.calls[request.mock.calls.length - 1]![1] as {
      query: Record<string, string | number>
    }).query
    expect(query).toMatchObject({ subject: 'informatics', student_id: 'student-1' })
    expect(query).not.toHaveProperty('assignment_id')
    expect(Object.values(query)).not.toContain('')

    await fieldSelect('Вариант (опционально)').setValue('5')
    await flushPromises()
    await fieldSelect('Назначение').setValue(DYNAMICS_ALL_OPTION)
    await flushPromises()
    query = (request.mock.calls[request.mock.calls.length - 1]![1] as {
      query: Record<string, string | number>
    }).query
    expect(query).toMatchObject({ test_template_id: 5 })
    expect(query).not.toHaveProperty('assignment_id')

    await fieldSelect('Вариант (опционально)').setValue(DYNAMICS_ALL_OPTION)
    await flushPromises()
    query = (request.mock.calls[request.mock.calls.length - 1]![1] as {
      query: Record<string, string | number>
    }).query
    expect(query).not.toHaveProperty('test_template_id')
    expect(query).not.toHaveProperty('assignment_id')
    expect(Object.values(query)).not.toContain('')
    vi.unstubAllGlobals()
  })
})

describe('динамика: точки с одинаковым finished_at не сливаются', () => {
  it('сохраняет обе точки и клик открывает точный attempt_id', async () => {
    const request = vi.fn(async () => ({
      context: null,
      period_granularity: 'day',
      denominator: null,
      attempts: [
        makeAttempt({
          attempt_id: 'attempt-a',
          assignment_id: 12,
          username: 'ivan',
          started_at: '2026-01-10T09:00:00',
          finished_at: '2026-01-10T10:00:00',
          raw_score_percent: 40
        }),
        makeAttempt({
          attempt_id: 'attempt-b',
          assignment_id: 12,
          username: 'ivan',
          started_at: '2026-01-10T09:05:00',
          finished_at: '2026-01-10T10:00:00',
          raw_score_percent: 80
        })
      ],
      group_series: null,
      group_time_series: [],
      task_heatmap: null
    }))
    vi.stubGlobal('useApi', () => ({ request }))

    const lineChartStub = {
      name: 'AnalyticsLineChart',
      props: ['data', 'options', 'height'],
      template: '<div class="line-chart-stub" />'
    }

    const wrapper = mount(Dynamics, {
      props: {
        subjects: [{ code: 'informatics', name: 'Информатика' } as never],
        groups: [],
        assignments: [makeAssignment({ id: 12, student_id: 'student-1', student_username: 'ivan' }) as never],
        students: [{ student_id: 'student-1', username: 'ivan' }],
        initialAssignmentId: 12
      },
      global: { stubs: { ...dynamicsStubs, AnalyticsLineChart: lineChartStub } }
    })
    await flushPromises()

    const lineChart = wrapper.findComponent({ name: 'AnalyticsLineChart' })
    const data = lineChart.props('data') as {
      labels: string[]
      datasets: Array<{ data: Array<number | null> }>
    }
    expect(data.datasets).toHaveLength(1)
    expect(data.datasets[0]!.data).toEqual([40, 80])
    expect(data.labels).toHaveLength(2)
    expect(data.labels[0]).toBe(data.labels[1])

    const options = lineChart.props('options') as {
      onClick?: (event: unknown, elements: Array<{ datasetIndex: number, index: number }>) => void
    }
    options.onClick?.(null, [{ datasetIndex: 0, index: 1 }])
    expect(wrapper.emitted('open-attempt')).toEqual([
      [{ attemptId: 'attempt-b', username: 'ivan' }]
    ])

    options.onClick?.(null, [{ datasetIndex: 0, index: 0 }])
    expect(wrapper.emitted('open-attempt')).toEqual([
      [{ attemptId: 'attempt-b', username: 'ivan' }],
      [{ attemptId: 'attempt-a', username: 'ivan' }]
    ])
    vi.unstubAllGlobals()
  })
})
