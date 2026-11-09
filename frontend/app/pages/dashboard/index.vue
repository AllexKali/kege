<script setup lang="ts">
import type { NavigationMenuItem } from '@nuxt/ui'

definePageMeta({ title: 'Обзор' })

const auth = useAuth()
const navigation = useDashboardNav()

const descriptions: Record<string, string> = {
  '/dashboard': 'Главная страница платформы.',
  '/dashboard/calendar': 'Уроки, занятия, дедлайны и сдача заданий.',
  '/dashboard/groups': 'Группы, ученики и приглашения в группу.',
  '/dashboard/knowledge': 'База заданий и авторских решений.',
  '/dashboard/variants': 'Импорт, просмотр и редактирование вариантов.',
  '/dashboard/assignments': 'Назначения, сроки и прохождение вариантов.',
  '/dashboard/reviews': 'Развёрнутые ответы, ожидающие проверки.',
  '/dashboard/students': 'Ученики и управление их учётными записями.',
  '/dashboard/analytics': 'Результаты учеников и статистика по заданиям.',
  '/dashboard/score-scales': 'Настройка шкал перевода первичного балла.',
  '/dashboard/users': 'Учётные записи и роли пользователей платформы.',
  '/dashboard/subjects': 'Предметы и их настройки.',
  '/dashboard/results': 'История попыток и разбор решений.',
  '/dashboard/profile': 'Данные профиля и настройки учётной записи.'
}

const quickLinks = computed(() => navigation.items.value
  .flat()
  .flatMap((item: NavigationMenuItem) => {
    if (typeof item.to !== 'string' || typeof item.label !== 'string') return []
    return [{
      label: item.label,
      description: descriptions[item.to] ?? 'Открыть раздел платформы.',
      icon: typeof item.icon === 'string' ? item.icon : 'i-lucide-layout-grid',
      to: item.to
    }]
  }))
</script>

<template>
  <div class="space-y-6">
    <UCard>
      <div class="flex items-center gap-4">
        <UAvatar
          :alt="auth.displayName.value"
          size="xl"
        />
        <div>
          <h1 class="text-xl font-semibold text-highlighted">
            Здравствуйте, {{ auth.displayName.value }}!
          </h1>
          <p class="mt-1 text-sm text-muted">
            Вы вошли в платформу КЕГЭ как
            <UBadge
              :label="roleLabel(auth.primaryRole.value)"
              color="primary"
              variant="subtle"
            />
          </p>
        </div>
      </div>
    </UCard>

    <div class="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <section class="space-y-3">
        <div>
          <h2 class="text-lg font-semibold text-highlighted">
            Разделы платформы
          </h2>
          <p class="text-sm text-muted">
            Быстрый доступ ко всем пунктам вашего меню.
          </p>
        </div>

        <div class="grid gap-4 sm:grid-cols-2">
          <NuxtLink
            v-for="link in quickLinks"
            :key="link.to"
            :to="link.to"
            class="group"
          >
            <UCard class="h-full transition group-hover:ring-2 group-hover:ring-primary/50">
              <div class="flex items-start gap-3">
                <span class="flex size-10 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <UIcon
                    :name="link.icon"
                    class="size-5"
                  />
                </span>
                <div class="min-w-0">
                  <h3 class="flex items-center gap-1 font-semibold text-highlighted">
                    {{ link.label }}
                    <UIcon
                      name="i-lucide-arrow-right"
                      class="size-4 -translate-x-1 opacity-0 transition group-hover:translate-x-0 group-hover:opacity-100"
                    />
                  </h3>
                  <p class="mt-1 text-sm text-muted">
                    {{ link.description }}
                  </p>
                </div>
              </div>
            </UCard>
          </NuxtLink>
        </div>
      </section>

      <DashboardMiniCalendar class="lg:self-start" />
    </div>
  </div>
</template>
