import type { AssignmentAnalytics, VariantAnalytics } from '~/types/api'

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
     */
    variant: (testTemplateId: number, groupId?: number) =>
      request<VariantAnalytics>(`/api/v1/analytics/variants/${testTemplateId}`, {
        query: groupId != null ? { group_id: groupId } : undefined
      })
  }
}
