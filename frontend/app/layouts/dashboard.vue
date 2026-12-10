<script setup lang="ts">
import type { DropdownMenuItem } from '@nuxt/ui'

const auth = useAuth()
const route = useRoute()
const router = useRouter()
const toast = useToast()
const { items } = useDashboardNav()
const notificationsApi = useNotificationsApi()
const unreadNotifications = useState<number>('unread_notifications', () => 0)
let notificationTimer: ReturnType<typeof setInterval> | null = null

const pageTitle = computed(() => (route.meta.title as string | undefined) || 'КЕГЭ')

const userMenu = computed<DropdownMenuItem[][]>(() => [
  [{
    type: 'label',
    label: auth.displayName.value
  }],
  [{
    label: 'Профиль',
    icon: 'i-lucide-user-cog',
    to: '/dashboard/profile'
  }, {
    label: 'Сменить пароль',
    icon: 'i-lucide-key-round',
    to: '/dashboard/profile'
  }],
  [{
    label: 'Выйти',
    icon: 'i-lucide-log-out',
    onSelect: signOut
  }]
])

function signOut() {
  auth.logout()
  toast.add({ title: 'Вы вышли из аккаунта', color: 'neutral' })
  router.push('/login')
}

async function loadNotificationCount() {
  try {
    unreadNotifications.value = (await notificationsApi.list(true)).unread
  } catch {
    // Уведомления не должны блокировать работу кабинета.
  }
}

onMounted(loadNotificationCount)

onBeforeUnmount(() => {
  if (notificationTimer) {
    clearInterval(notificationTimer)
  }
})

onMounted(() => {
  notificationTimer = setInterval(loadNotificationCount, 60 * 1000)
})
</script>

<template>
  <UDashboardGroup>
    <UDashboardSidebar
      collapsible
      resizable
      :ui="{ footer: 'border-t border-default' }"
    >
      <template #header="{ collapsed }">
        <NuxtLink
          to="/dashboard"
          class="flex items-center gap-2"
          aria-label="КЕГЭ"
        >
          <UIcon
            v-if="collapsed"
            name="i-lucide-graduation-cap"
            class="size-6 text-primary mx-auto"
          />
          <AppLogo v-else />
        </NuxtLink>
      </template>

      <template #default="{ collapsed }">
        <UNavigationMenu
          :collapsed="collapsed"
          :items="items[0]"
          orientation="vertical"
        />
        <UNavigationMenu
          :collapsed="collapsed"
          :items="items[1]"
          orientation="vertical"
          class="mt-auto"
        />
      </template>

      <template #footer="{ collapsed }">
        <UDropdownMenu
          :items="userMenu"
          :content="{ align: 'start' }"
          class="w-full"
        >
          <UButton
            :label="collapsed ? undefined : auth.displayName.value"
            :avatar="{ icon: 'i-lucide-user' }"
            color="neutral"
            variant="ghost"
            class="w-full"
            :block="collapsed"
          />
        </UDropdownMenu>
      </template>
    </UDashboardSidebar>

    <UDashboardPanel id="main">
      <template #header>
        <UDashboardNavbar :title="pageTitle">
          <template #leading>
            <UDashboardSidebarCollapse />
          </template>
          <template #right>
            <UBadge
              :label="roleLabel(auth.primaryRole.value)"
              color="primary"
              variant="subtle"
            />
            <UButton
              to="/dashboard/notifications"
              icon="i-lucide-bell"
              color="neutral"
              variant="ghost"
              class="relative"
              aria-label="Уведомления"
            >
              <UBadge
                v-if="unreadNotifications"
                :label="String(unreadNotifications)"
                color="error"
                size="xs"
                class="pointer-events-none absolute -right-1 -top-1 min-w-5 justify-center ring-2 ring-default"
              />
            </UButton>
            <UColorModeButton />
          </template>
        </UDashboardNavbar>
      </template>

      <template #body>
        <slot />
      </template>

      <template #footer>
        <SiteFooter />
      </template>
    </UDashboardPanel>
  </UDashboardGroup>
</template>
