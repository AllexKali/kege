import type {
  AnalyticsStudentsResponse,
  AssignmentAnalytics,
  CriteriaAnalytics,
  CriteriaReasons,
  DynamicsParams,
  DynamicsResponse,
  StudentAnalytics,
  StudentCriteriaAnalytics,
  StudentTasksAnalytics,
  TaskMasteryParams,
  TaskMasteryResponse,
  VariantAnalytics,
  VariantOverviewParams,
  VariantOverviewResponse
} from '~/types/api'
import { variantOverviewQuery } from '~/utils/analyticsOverview'
import { dynamicsQuery } from '~/utils/analyticsDynamics'

/**
 * Сводная аналитика по назначениям (backend: /api/v1/analytics).
 */
export function useAnalyticsApi() {
  const { request } = useApi()

  return {
    /** Матрица «ученики × задания» по конкретному назначению. */
    assignment: (assignmentId: number) =>
      request<AssignmentAnalytics>(`/api/v1/analytics/assignments/${assignmentId}`),

    /**
     * Аналитика по варианту: все ученики, которым он назначен (во всех группах),
     * и их последняя попытка. `groupId` опционально ограничивает одной группой.
     * Legacy-контракт; новый экран использует `variantOverview`.
     */
    variant: (testTemplateId: number, groupId?: number) =>
      request<VariantAnalytics>(`/api/v1/analytics/variants/${testTemplateId}`, {
        query: groupId != null ? { group_id: groupId } : undefined
      }),

    /**
     * Основной контракт разбора варианта (ТЗ №3, этап 1): фильтры области,
     * правила попыток, матрица «ученики × задания», воронка и распределения.
     */
    variantOverview: (testTemplateId: number, params: VariantOverviewParams = {}) =>
      request<VariantOverviewResponse>(`/api/v1/analytics/variants/${testTemplateId}/overview`, {
        query: variantOverviewQuery(params)
      }),

    /**
     * Динамика по времени (ТЗ №3, этап 2): реальные завершённые попытки ученика
     * или агрегат группы, пересдачи в одной серии и тепловая карта по номерам.
     * `subject` обязателен, ученик и группа взаимоисключающие.
     */
    dynamics: (params: DynamicsParams) =>
      request<DynamicsResponse>('/api/v1/analytics/dynamics', {
        query: dynamicsQuery(params)
      }),

    /**
     * Успеваемость ученика: все попытки, средний и тестовый балл.
     *
     * Доступен учителю (по своим ученикам) и самому ученику. Карточка не привязана
     * к выбранному варианту — в отличие от срезов по назначению/варианту.
     */
    student: (studentId: string) =>
      request<StudentAnalytics>(`/api/v1/analytics/students/${studentId}`),

    /**
     * Срез по критериям Части 2 (ТЗ, раздел 12): где теряются баллы чаще всего.
     * `subject` обязателен — номера заданий разных предметов не объединяются.
     */
    criteria: (subject: string, scope: AnalyticsScope = {}) =>
      request<CriteriaAnalytics>('/api/v1/analytics/criteria', {
        query: scopeQuery(subject, scope)
      }),

    /** Срез по типовым причинам снятия баллов (журнал замечаний). */
    criteriaReasons: (subject: string, scope: AnalyticsScope = {}) =>
      request<CriteriaReasons>('/api/v1/analytics/criteria/reasons', {
        query: scopeQuery(subject, scope)
      }),

    /** Динамика ученика по критериям Части 2 (ТЗ, раздел 12). */
    studentCriteria: (studentId: string, subject?: string) =>
      request<StudentCriteriaAnalytics>(`/api/v1/analytics/students/${studentId}/criteria`, {
        query: subject ? { subject } : undefined
      }),

    /**
     * Сводка по ученикам для вкладки «Ученики»: попытки, средние первичный и
     * тестовый баллы, группы, последняя активность.
     */
    students: (params: AnalyticsStudentsParams = {}) =>
      request<AnalyticsStudentsResponse>('/api/v1/analytics/students', {
        query: studentsQuery(params)
      }),

    /** Срез по заданиям одного ученика: как он решал каждый номер. */
    studentTasks: (studentId: string, subject?: string) =>
      request<StudentTasksAnalytics>(`/api/v1/analytics/students/${studentId}/tasks`, {
        query: subject ? { subject } : undefined
      }),

    /**
     * Успешность по номерам заданий предмета: предмет, группа или ученик.
     * Учитываются все сохранённые ответы, включая черновики и тренажёр.
     */
    taskMastery: (params: TaskMasteryParams) =>
      request<TaskMasteryResponse>('/api/v1/analytics/task-mastery', {
        query: taskMasteryQuery(params)
      })
  }
}

/** Сериализация фильтров отчёта по номерам (пустые значения не отправляем). */
function taskMasteryQuery(params: TaskMasteryParams) {
  const query: Record<string, string | number | boolean> = {
    subject: params.subject,
    scope: params.scope
  }
  if (params.groupId != null) {
    query.group_id = params.groupId
  }
  if (params.studentId) {
    query.student_id = params.studentId
  }
  if (params.dateFrom) {
    query.date_from = params.dateFrom
  }
  if (params.dateTo) {
    query.date_to = params.dateTo
  }
  if (params.modes?.length) {
    query.modes = params.modes.join(',')
  }
  if (params.includeDrafts != null) {
    query.include_drafts = params.includeDrafts
  }
  if (params.attemptRule) {
    query.attempt_rule = params.attemptRule
  }
  return query
}

/** Фильтры сводки по ученикам. */
export interface AnalyticsStudentsParams {
  groupId?: number
  subject?: string
  search?: string
}

function studentsQuery(params: AnalyticsStudentsParams) {
  const query: Record<string, string | number> = {}
  if (params.groupId != null) {
    query.group_id = params.groupId
  }
  if (params.subject) {
    query.subject = params.subject
  }
  if (params.search?.trim()) {
    query.search = params.search.trim()
  }
  return query
}

/** Ограничение среза аналитики: назначение, вариант и/или группа. */
interface AnalyticsScope {
  assignmentId?: number
  testTemplateId?: number
  groupId?: number
}

/** Убирает пустые параметры: backend не должен получать `undefined`. */
function scopeQuery(subject: string, scope: AnalyticsScope) {
  const query: Record<string, string | number> = { subject }
  if (scope.assignmentId != null) {
    query.assignment_id = scope.assignmentId
  }
  if (scope.testTemplateId != null) {
    query.test_template_id = scope.testTemplateId
  }
  if (scope.groupId != null) {
    query.group_id = scope.groupId
  }
  return query
}
