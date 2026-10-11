/**
 * При старте SPA восстанавливаем токен из localStorage и подгружаем профиль,
 * чтобы меню и защищённые страницы сразу знали роль пользователя.
 */
export default defineNuxtPlugin(async () => {
  const auth = useAuth()
  auth.restore()
  if (auth.token.value && !auth.user.value) {
    await auth.fetchMe()
  }
})
