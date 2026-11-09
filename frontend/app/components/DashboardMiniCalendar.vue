<script setup lang="ts">
import type { CalendarItem } from '~/types/api'
import { parseUtc } from '~/utils/datetime'

const calendarApi = useCalendarApi()

const month = ref(new Date(new Date().getFullYear(), new Date().getMonth(), 1))
const selectedDay = ref(new Date())
const items = ref<CalendarItem[]>([])
const loading = ref(false)
const errorMessage = ref('')

const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс']

const monthLabel = computed(() => month.value.toLocaleDateString('ru-RU', { month: 'long', year: 'numeric' }))
const selectedLabel = computed(() => selectedDay.value.toLocaleDateString('ru-RU', {
  weekday: 'short',
  day: 'numeric',
  month: 'long'
}))

function localDateKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function itemDateKeys(item: CalendarItem): string[] {
  const values = [item.start_time, item.soft_deadline, item.deadline, item.submitted_at]
  for (const submission of item.submissions) {
    values.push(submission.submitted_at)
  }

  const keys = new Set<string>()
  for (const value of values) {
    const date = parseUtc(value)
    if (date) keys.add(localDateKey(date))
  }
  return [...keys]
}

const eventsByDay = computed(() => {
  const map = new Map<string, CalendarItem[]>()
  for (const item of items.value) {
    for (const key of itemDateKeys(item)) {
      const dayItems = map.get(key) ?? []
      dayItems.push(item)
      map.set(key, dayItems)
    }
  }
  return map
})

const calendarDays = computed(() => {
  const first = new Date(month.value.getFullYear(), month.value.getMonth(), 1)
  const mondayOffset = (first.getDay() + 6) % 7
  const gridStart = new Date(first.getFullYear(), first.getMonth(), 1 - mondayOffset)
  return Array.from({ length: 42 }, (_, index) => new Date(gridStart.getFullYear(), gridStart.getMonth(), gridStart.getDate() + index))
})

const days = computed(() => calendarDays.value.map((date) => {
  const key = localDateKey(date)
  return { date, key, items: eventsByDay.value.get(key) ?? [] }
}))

const selectedItems = computed(() => eventsByDay.value.get(localDateKey(selectedDay.value)) ?? [])
const todayKey = localDateKey(new Date())

function dayClass(day: Date): string {
  const key = localDateKey(day)
  const isSelected = key === localDateKey(selectedDay.value)
  const isToday = key === todayKey
  const inMonth = day.getMonth() === month.value.getMonth()
  return [
    'relative flex h-9 flex-col items-center justify-center rounded-lg text-sm transition-colors',
    inMonth ? 'text-toned hover:bg-elevated' : 'text-dimmed',
    isSelected ? 'bg-primary/10 font-semibold text-primary ring-1 ring-inset ring-primary' : '',
    isToday && !isSelected ? 'font-semibold text-primary' : ''
  ].filter(Boolean).join(' ')
}

function colorClass(value: CalendarItem['color']): string {
  return ({
    blue: 'bg-sky-500',
    violet: 'bg-violet-500',
    green: 'bg-emerald-500',
    orange: 'bg-orange-500',
    rose: 'bg-rose-500',
    teal: 'bg-teal-500'
  })[value]
}

function formatTime(value?: string | null): string {
  const date = parseUtc(value)
  return date ? date.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }) : ''
}

function itemMeta(item: CalendarItem): string {
  return [formatTime(item.start_time), item.group_name ?? item.student_name]
    .filter(Boolean)
    .join(' · ')
}

function rangeValue(date: Date): string {
  return date.toISOString().slice(0, 19)
}

async function loadCalendar() {
  loading.value = true
  errorMessage.value = ''
  const startLocal = new Date(month.value.getFullYear(), month.value.getMonth(), 1 - 7)
  const endLocal = new Date(month.value.getFullYear(), month.value.getMonth() + 1, 8)
  try {
    items.value = await calendarApi.list(rangeValue(startLocal), rangeValue(endLocal))
  } catch (error) {
    errorMessage.value = apiErrorMessage(error, 'Не удалось загрузить календарь')
  } finally {
    loading.value = false
  }
}

function changeMonth(delta: number) {
  month.value = new Date(month.value.getFullYear(), month.value.getMonth() + delta, 1)
  selectedDay.value = new Date(month.value)
  void loadCalendar()
}

function goToday() {
  const today = new Date()
  month.value = new Date(today.getFullYear(), today.getMonth(), 1)
  selectedDay.value = today
  void loadCalendar()
}

onMounted(() => {
  void loadCalendar()
})
</script>

<template>
  <UCard :ui="{ body: 'p-3 sm:p-4' }">
    <template #header>
      <div class="flex items-center justify-between gap-2">
        <div class="min-w-0">
          <p class="text-xs font-medium uppercase tracking-wide text-muted">
            Календарь
          </p>
          <h2 class="mt-0.5 truncate font-semibold capitalize text-highlighted">
            {{ monthLabel }}
          </h2>
        </div>
        <div class="flex shrink-0 items-center gap-1">
          <UButton
            icon="i-lucide-chevron-left"
            color="neutral"
            variant="ghost"
            size="xs"
            aria-label="Предыдущий месяц"
            @click="changeMonth(-1)"
          />
          <UButton
            label="Сегодня"
            color="neutral"
            variant="ghost"
            size="xs"
            @click="goToday"
          />
          <UButton
            icon="i-lucide-chevron-right"
            color="neutral"
            variant="ghost"
            size="xs"
            aria-label="Следующий месяц"
            @click="changeMonth(1)"
          />
        </div>
      </div>
    </template>

    <div class="grid grid-cols-7 gap-1">
      <span
        v-for="weekday in weekdays"
        :key="weekday"
        class="pb-1 text-center text-[11px] font-medium text-muted"
      >
        {{ weekday }}
      </span>
      <button
        v-for="day in days"
        :key="day.key"
        type="button"
        :class="dayClass(day.date)"
        :aria-label="day.date.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric' })"
        :aria-pressed="day.key === localDateKey(selectedDay)"
        @click="selectedDay = day.date"
      >
        <span>{{ day.date.getDate() }}</span>
        <span class="mt-0.5 flex h-1 items-center gap-0.5">
          <span
            v-for="item in day.items.slice(0, 3)"
            :key="item.id"
            :class="['size-1 rounded-full', colorClass(item.color)]"
          />
        </span>
      </button>
    </div>

    <p
      v-if="loading"
      class="mt-2 text-center text-[11px] text-muted"
    >
      Обновляем календарь…
    </p>
    <p
      v-else-if="errorMessage"
      class="mt-2 text-center text-[11px] text-error"
    >
      {{ errorMessage }}
    </p>

    <div class="mt-4 border-t border-default pt-3">
      <div class="flex items-baseline justify-between gap-2">
        <p class="text-xs font-medium uppercase tracking-wide text-muted">
          На день
        </p>
        <p class="truncate text-xs capitalize text-muted">
          {{ selectedLabel }}
        </p>
      </div>

      <p
        v-if="!selectedItems.length"
        class="mt-2 text-sm text-muted"
      >
        Событий нет
      </p>
      <ul
        v-else
        class="mt-2 space-y-2"
      >
        <li
          v-for="item in selectedItems.slice(0, 4)"
          :key="item.id"
          class="flex items-start gap-2"
        >
          <span :class="['mt-1.5 size-1.5 shrink-0 rounded-full', colorClass(item.color)]" />
          <div class="min-w-0">
            <p class="truncate text-sm font-medium text-toned">
              {{ item.title }}
            </p>
            <p class="truncate text-xs text-muted">
              {{ itemMeta(item) }}
            </p>
          </div>
        </li>
        <li
          v-if="selectedItems.length > 4"
          class="text-xs text-muted"
        >
          +{{ selectedItems.length - 4 }} ещё
        </li>
      </ul>
    </div>

    <template #footer>
      <UButton
        to="/dashboard/calendar"
        label="Открыть календарь"
        icon="i-lucide-calendar-days"
        color="neutral"
        variant="soft"
        size="sm"
        block
      />
    </template>
  </UCard>
</template>
