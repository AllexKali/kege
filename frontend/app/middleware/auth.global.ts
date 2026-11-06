import type { RoleName } from '~/types/api'

/**
 * Глобальный guard: '/' уводит на дашборд или логин, защищённые страницы
 * требуют валидный JWT, опционально проверяется роль (`meta.roles`).
 */
export default defineNuxtRouteMiddleware(async (to) => {
  const auth = useAuth()

  if (!auth.token.value) {
    auth.restore()
  }

  if (to.path === '/') {
    return navigateTo(auth.token.value ? '/dashboard' : '/login')
  }

  if (to.path === '/login') {
    if (auth.token.value) {
      return navigateTo('/dashboard')
    }
    return
  }

  if (to.meta.public) {
    return
  }

  if (!auth.token.value) {
    return navigateTo({ path: '/login', query: { redirect: to.fullPath } })
  }

  if (!auth.user.value) {
    const me = await auth.fetchMe()
    // fetchMe вернул null и очистил токен — только если сервер ответил 401/403.
    // При временной недоступности токен остаётся, и уводить на логин нельзя:
    // иначе весь класс «вылетает» из-за короткого сбоя.
    if (!me && !auth.token.value) {
      return navigateTo({ path: '/login', query: { redirect: to.fullPath } })
    }
  }

  const requiredRoles = to.meta.roles as string[] | undefined
  if (requiredRoles && !requiredRoles.some(role => auth.roles.value.includes(role as RoleName))) {
    return navigateTo('/dashboard')
  }
})
