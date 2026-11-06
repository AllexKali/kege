import type { RoleName, Token, UserResponse } from '~/types/api'
import { httpStatus } from '~/utils/httpRetry'

const TOKEN_KEY = 'kege_token'

/**
 * Состояние авторизации приложения.
 *
 * В SPA-режиме токен хранится в localStorage и в `useState`.
 * Никакой саморегистрации нет — учётные данные выдаёт учитель/админ.
 */
export function useAuth() {
  const token = useState<string | null>('auth_token', () => null)
  const user = useState<UserResponse | null>('auth_user', () => null)
  const { request } = useApi()

  const roles = computed<RoleName[]>(() => (user.value?.roles.map(r => r.name) as RoleName[]) || [])
  const isAuthenticated = computed(() => Boolean(token.value))
  const isAdmin = computed(() => roles.value.includes('admin'))
  const isTeacher = computed(() => roles.value.includes('teacher') || isAdmin.value)
  const isStudent = computed(() => roles.value.includes('student'))

  const displayName = computed(() => user.value?.username || 'Пользователь')
  const primaryRole = computed<RoleName>(() => {
    if (isAdmin.value) return 'admin'
    if (isTeacher.value) return 'teacher'
    return 'student'
  })

  function setToken(value: string | null) {
    token.value = value
    if (import.meta.client) {
      if (value) {
        localStorage.setItem(TOKEN_KEY, value)
      } else {
        localStorage.removeItem(TOKEN_KEY)
      }
    }
  }

  /** Восстанавливает токен из localStorage (вызывается при старте приложения). */
  function restore() {
    if (!import.meta.client) {
      return
    }
    const stored = localStorage.getItem(TOKEN_KEY)
    if (stored) {
      token.value = stored
    }
  }

  /** Загружает профиль текущего пользователя (GET /auth/me). */
  async function fetchMe(): Promise<UserResponse | null> {
    if (!token.value) {
      return null
    }
    try {
      user.value = await request<UserResponse>('/api/v1/auth/me')
      return user.value
    } catch (err) {
      const status = httpStatus(err)
      // Токен недействителен — только тогда разлогиниваем.
      if (status === 401 || status === 403) {
        logout()
        return null
      }
      // Сервер временно недоступен (сеть/502/503/504). Не выбрасываем ученика
      // на логин и не теряем токен: он сможет продолжить работу, как только
      // backend ответит, а страница покажет ошибку загрузки с повтором.
      return user.value
    }
  }

  /** Вход по логину/паролю (OAuth2PasswordRequestForm → form-urlencoded). */
  async function login(username: string, password: string): Promise<UserResponse | null> {
    const body = new URLSearchParams({ username, password })
    const res = await request<Token>('/api/v1/auth/login', {
      method: 'POST',
      body,
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      // Повтор входа безопасен: при потере ответа сервер просто выдаст новый токен.
      retryPolicy: true
    })
    setToken(res.access_token)
    return await fetchMe()
  }

  function logout() {
    setToken(null)
    user.value = null
  }

  return {
    token,
    user,
    roles,
    isAuthenticated,
    isAdmin,
    isTeacher,
    isStudent,
    displayName,
    primaryRole,
    login,
    logout,
    fetchMe,
    restore,
    setToken
  }
}
