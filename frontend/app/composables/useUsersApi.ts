import type {
  BulkCreateResponse,
  BulkCreateStudents,
  CreatedUserResponse,
  DeleteUserResponse,
  RoleName,
  StudentCredentialsList,
  StudentProfile,
  StudentProfileUpdate,
  StudentSource,
  StudentSourceCreate,
  UserCreate,
  UserListResponse,
  UserResponse,
  UserUpdate
} from '~/types/api'

/**
 * Методы работы с пользователями (backend: /api/v1/users).
 */
export function useUsersApi() {
  const { request } = useApi()

  return {
    list: (params: { role?: RoleName, search?: string, limit?: number, offset?: number } = {}) =>
      request<UserListResponse>('/api/v1/users/', { query: params }),

    /** Логины и пароли учеников (пароль виден, пока ученик не сменил его сам). */
    credentials: (params: { group_id?: number, search?: string } = {}) =>
      request<StudentCredentialsList>('/api/v1/users/credentials', { query: params }),

    create: (body: UserCreate) =>
      request<CreatedUserResponse>('/api/v1/users/', { method: 'POST', body }),

    bulkCreate: (body: BulkCreateStudents) =>
      request<BulkCreateResponse>('/api/v1/users/bulk', { method: 'POST', body }),

    update: (id: string, body: UserUpdate) =>
      request<UserResponse>(`/api/v1/users/${id}`, { method: 'PATCH', body }),

    remove: (id: string) =>
      request<DeleteUserResponse>(`/api/v1/users/${id}`, { method: 'DELETE' }),

    /** Профиль ученика в кабинете репетитора. */
    getProfile: (id: string) =>
      request<StudentProfile>(`/api/v1/users/${id}/profile`),

    updateProfile: (id: string, body: StudentProfileUpdate) =>
      request<StudentProfile>(`/api/v1/users/${id}/profile`, { method: 'PUT', body }),

    /** Источники, откуда приходят ученики. */
    listSources: () =>
      request<StudentSource[]>('/api/v1/student-sources'),

    createSource: (body: StudentSourceCreate) =>
      request<StudentSource>('/api/v1/student-sources', { method: 'POST', body })
  }
}
