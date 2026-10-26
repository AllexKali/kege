<script setup lang="ts">
import type { RoleName } from '~/types/api'

definePageMeta({ title: 'Обзор' })

const auth = useAuth()

interface QuickLink {
  label: string
  description: string
  icon: string
  to: string
  roles: RoleName[]
}

const allLinks: QuickLink[] = [
  {
    label: 'Группы',
    description: 'Управление учебными группами, инвайт-коды, состав',
    icon: 'i-lucide-users-round',
    to: '/dashboard/groups',
    roles: ['teacher', 'admin']
  },
  {
    label: 'Варианты (КИМ)',
    description: 'Импорт вариантов с kompege.ru, просмотр и правка задач',
    icon: 'i-lucide-file-stack',
    to: '/dashboard/variants',
    roles: ['teacher', 'admin']
  },
  {
    label: 'Назначения',
    description: 'Выдача вариантов группам и ученикам, время окончания, попытки',
    icon: 'i-lucide-calendar-clock',
    to: '/dashboard/assignments',
    roles: ['teacher', 'admin']
  },
  {
    label: 'Ученики',
    description: 'Создание учеников, логины и пароли, сброс доступа',
    icon: 'i-lucide-user-search',
    to: '/dashboard/students',
    roles: ['teacher', 'admin']
  },
  {
    label: 'К проверке',
    description: 'Развёрнутые ответы Части 2, ожидающие ручной проверки',
    icon: 'i-lucide-clipboard-check',
    to: '/dashboard/reviews',
    roles: ['teacher', 'admin']
  },
  {
    label: 'Аналитика',
    description: 'Статистика по назначениям, группам и заданиям',
    icon: 'i-lucide-chart-column',
    to: '/dashboard/analytics',
    roles: ['teacher', 'admin']
  },
  {
    label: 'Пользователи',
    description: 'Создание учителей и управление аккаунтами',
    icon: 'i-lucide-shield-check',
    to: '/dashboard/users',
    roles: ['admin']
  },
  {
    label: 'Мои группы',
    description: 'Группы, в которых вы состоите, и вход по инвайт-коду',
    icon: 'i-lucide-users-round',
    to: '/dashboard/groups',
    roles: ['student']
  },
  {
    label: 'Задания',
    description: 'Назначенные варианты и начало прохождения',
    icon: 'i-lucide-list-checks',
    to: '/dashboard/assignments',
    roles: ['student']
  },
  {
    label: 'Мои результаты',
    description: 'История попыток и подробный разбор решений',
    icon: 'i-lucide-trophy',
    to: '/dashboard/results',
    roles: ['student']
  },
  {
    label: 'Профиль',
    description: 'Профиль пользователя и смена пароля',
    icon: 'i-lucide-user-cog',
    to: '/dashboard/profile',
    roles: ['student', 'teacher', 'admin']
  }
]
</script>

<template>
  <div class="space-y-6">
    <UCard>
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div class="flex items-center gap-4">
          <UAvatar
            :alt="auth.displayName.value"
            size="xl"
          />
          <div>
            <h1 class="text-xl font-semibold text-highlighted">
              Здравствуйте, {{ auth.displayName.value }}!
            </h1>
            <p class="text-sm text-muted">
              Вы вошли в платформу КЕГЭ как <UBadge
                :label="roleLabel(auth.primaryRole.value)"
                color="primary"
                variant="subtle"
              />
            </p>
          </div>
        </div>

        <UButton
          to="/dashboard/profile"
          label="Профиль"
          icon="i-lucide-user-cog"
          color="neutral"
          variant="outline"
        />
      </div>
    </UCard>

    <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <NuxtLink
        v-for="link in allLinks.filter(l => l.roles.includes(auth.primaryRole.value))"
        :key="link.to"
        :to="link.to"
        class="group"
      >
        <UCard class="h-full transition group-hover:ring-primary/50 group-hover:ring-2">
          <div class="flex items-start gap-3">
            <span class="flex items-center justify-center size-10 rounded-lg bg-primary/10 text-primary shrink-0">
              <UIcon
                :name="link.icon"
                class="size-5"
              />
            </span>
            <div class="min-w-0">
              <h3 class="font-semibold text-highlighted flex items-center gap-1">
                {{ link.label }}
                <UIcon
                  name="i-lucide-arrow-right"
                  class="size-4 opacity-0 -translate-x-1 transition group-hover:opacity-100 group-hover:translate-x-0"
                />
              </h3>
              <p class="text-sm text-muted mt-1">
                {{ link.description }}
              </p>
            </div>
          </div>
        </UCard>
      </NuxtLink>
    </div>
  </div>
</template>
