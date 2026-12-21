import type { NavigationMenuItem } from '@nuxt/ui'

/**
 * Пункты меню сайдбара, зависящие от роли текущего пользователя.
 * Возвращает два блока: основной список и нижний (профиль).
 */
export function useDashboardNav() {
  const auth = useAuth()

  const items = computed<NavigationMenuItem[][]>(() => {
    const main: NavigationMenuItem[] = [
      { label: 'Обзор', icon: 'i-lucide-layout-dashboard', to: '/dashboard' }
    ]

    if (auth.isTeacher.value) {
      main.push(
        { label: 'Календарь', icon: 'i-lucide-calendar-days', to: '/dashboard/calendar' },
        { label: 'Журнал', icon: 'i-lucide-book-user', to: '/dashboard/journal' },
        { label: 'Группы', icon: 'i-lucide-users-round', to: '/dashboard/groups' },
        { label: 'Кабинет репетитора', icon: 'i-lucide-briefcase-business', to: '/dashboard/tutor' },
        { label: 'База знаний', icon: 'i-lucide-book-open', to: '/dashboard/knowledge' },
        { label: 'Варианты (КИМ)', icon: 'i-lucide-file-stack', to: '/dashboard/variants' },
        { label: 'Назначения', icon: 'i-lucide-calendar-clock', to: '/dashboard/assignments' },
        { label: 'К проверке', icon: 'i-lucide-clipboard-check', to: '/dashboard/reviews' },
        { label: 'Ученики', icon: 'i-lucide-user-search', to: '/dashboard/students' },
        { label: 'Аналитика', icon: 'i-lucide-chart-column', to: '/dashboard/analytics' },
        { label: 'Успешность по номерам', icon: 'i-lucide-target', to: '/dashboard/task-mastery' },
        { label: 'Шкала перевода', icon: 'i-lucide-scale', to: '/dashboard/score-scales' }
      )
      if (auth.isAdmin.value) {
        main.push(
          { label: 'Пользователи', icon: 'i-lucide-shield-check', to: '/dashboard/users' },
          { label: 'Предметы', icon: 'i-lucide-library-big', to: '/dashboard/subjects' }
        )
      }
    } else {
      main.push(
        { label: 'Календарь', icon: 'i-lucide-calendar-days', to: '/dashboard/calendar' },
        { label: 'Мои группы', icon: 'i-lucide-users-round', to: '/dashboard/groups' },
        { label: 'Задания', icon: 'i-lucide-list-checks', to: '/dashboard/assignments' },
        { label: 'Мои результаты', icon: 'i-lucide-trophy', to: '/dashboard/results' },
        { label: 'Уведомления', icon: 'i-lucide-bell', to: '/dashboard/notifications' }
      )
    }

    const footer: NavigationMenuItem[] = [
      { label: 'Профиль', icon: 'i-lucide-user-cog', to: '/dashboard/profile' }
    ]

    return [main, footer]
  })

  return { items }
}
