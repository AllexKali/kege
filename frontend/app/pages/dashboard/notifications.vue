<script setup lang="ts">
import type { NotificationItem } from '~/types/api'
import { richTextToText } from '~/utils/richText'
import { notificationTarget } from '~/utils/notifications'

definePageMeta({ title: 'Уведомления', roles: ['student', 'teacher', 'admin'] })

const api = useNotificationsApi()
const toast = useToast()
const items = ref<NotificationItem[]>([])
const unread = useState<number>('unread_notifications', () => 0)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    const result = await api.list()
    items.value = result.items
    unread.value = result.unread
  } catch (err) {
    toast.add({ title: apiErrorMessage(err, 'Не удалось загрузить уведомления'), color: 'error' })
  } finally {
    loading.value = false
  }
}

async function markRead(item: NotificationItem) {
  if (item.read_at) return
  try {
    const updated = await api.read(item.id)
    item.read_at = updated.read_at
    unread.value = Math.max(0, unread.value - 1)
  } catch (err) {
    toast.add({ title: apiErrorMessage(err, 'Не удалось отметить уведомление'), color: 'error' })
  }
}

async function markAllRead() {
  try {
    await api.readAll()
    items.value.forEach((item) => {
      item.read_at = item.read_at || new Date().toISOString()
    })
    unread.value = 0
  } catch (err) {
    toast.add({ title: apiErrorMessage(err, 'Не удалось отметить уведомления'), color: 'error' })
  }
}

async function openNotification(item: NotificationItem) {
  const target = notificationTarget(item)
  if (target) {
    window.open(target, '_blank')
  }
  await markRead(item)
}

onMounted(load)
</script>

<template>
  <div class="space-y-6">
    <div class="flex items-center justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Уведомления
        </h1>
        <p class="text-sm text-muted">
          Ответы учителя на работы, комментарии и файлы.
        </p>
      </div>
      <UButton
        v-if="unread"
        label="Прочитать всё"
        color="neutral"
        variant="outline"
        @click="markAllRead"
      />
    </div>

    <div
      v-if="loading"
      class="flex justify-center py-16"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
    </div>
    <div
      v-else-if="!items.length"
      class="rounded-xl border border-dashed border-default p-10 text-center text-muted"
    >
      Пока уведомлений нет.
    </div>
    <div
      v-else
      class="space-y-3"
    >
      <UCard
        v-for="item in items"
        :key="item.id"
        :class="item.read_at ? '' : 'border-primary/50 bg-primary/5'"
        class="cursor-pointer transition-colors hover:border-primary/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
        tabindex="0"
        role="button"
        :aria-label="`${item.title}. Открыть уведомление`"
        @click="openNotification(item)"
        @keydown.enter.prevent="openNotification(item)"
        @keydown.space.prevent="openNotification(item)"
      >
        <div class="flex gap-3">
          <UIcon
            :name="item.read_at ? 'i-lucide-mail-open' : 'i-lucide-mail'"
            class="mt-0.5 size-5 shrink-0 text-primary"
          />
          <div class="min-w-0">
            <p class="font-medium text-highlighted">
              {{ item.title }}
            </p>
            <p
              v-if="item.body"
              class="mt-1 whitespace-pre-wrap text-sm text-toned"
            >
              {{ richTextToText(item.body) }}
            </p>
            <p class="mt-2 text-xs text-muted">
              {{ formatDateTime(item.created_at) }}
            </p>
          </div>
        </div>
      </UCard>
    </div>
  </div>
</template>
