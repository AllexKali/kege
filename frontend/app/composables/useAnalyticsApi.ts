import type { AssignmentAnalytics } from '~/types/api'

/**
 * Сводная аналитика по назначениям (backend: /api/v1/analytics).
 */
export function useAnalyticsApi() {
  const { request } = useApi()

  return {
    /** Матрица «ученики × задания» с баллами и статусами по каждому заданию. */
    assignment: (assignmentId: number) =>
      request<AssignmentAnalytics>(`/api/v1/analytics/assignments/${assignmentId}`)
  }
}
