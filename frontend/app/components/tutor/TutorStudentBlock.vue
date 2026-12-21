<script setup lang="ts">
import type { TutorOverviewResponse } from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import TutorBalanceCard from '~/components/tutor/TutorBalanceCard.vue'
import { formatDateTime } from '~/utils/datetime'
import {
  isTutorPaymentExpired,
  TUTOR_HOMEWORK_STATUS_OPTIONS,
  TUTOR_LESSON_STATUS_OPTIONS,
  tutorDeepLink,
  tutorTargetLabel
} from '~/utils/tutor'

/** Блок учёта занятий на странице ученика: не заменяет аналитику и журнал. */
const props = defineProps<{
  studentId: string
  studentName?: string | null
}>()

const api = useTutorApi()
const data = ref<TutorOverviewResponse | null>(null)
const loading = ref(false)
const errorMessage = ref('')

async function load() {
  if (!props.studentId) return
  loading.value = true
  errorMessage.value = ''
  try {
    data.value = await api.studentOverview(props.studentId)
  } catch {
    errorMessage.value = 'Не удалось загрузить данные учёта занятий'
    data.value = null
  } finally {
    loading.value = false
  }
}

const lessons = computed(() => (data.value?.lessons ?? []).slice(0, 5))
const payments = computed(() => (data.value?.payments ?? []).slice(0, 5))
const homework = computed(() => (data.value?.homework ?? []).slice(0, 5))
const hasRows = computed(() => lessons.value.length > 0 || payments.value.length > 0 || homework.value.length > 0)

const lessonLink = tutorDeepLink('lessons', { studentId: props.studentId })
const paymentLink = tutorDeepLink('payments', { studentId: props.studentId, create: true })
const homeworkLink = tutorDeepLink('homework', { studentId: props.studentId })

onMounted(load)
</script>

<template>
  <section
    v-if="props.studentId"
    class="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 text-slate-900 shadow-sm"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold text-highlighted">
          Учёт занятий и оплат
        </h2>
        <p class="text-sm text-muted">
          Данные кабинета репетитора: оплаты, списания и домашние задания.
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <UButton
          label="Занятия"
          :to="lessonLink"
          icon="i-lucide-calendar-check"
          color="neutral"
          variant="soft"
          size="xs"
        />
        <UButton
          label="Добавить оплату"
          :to="paymentLink"
          icon="i-lucide-wallet"
          color="primary"
          variant="soft"
          size="xs"
        />
        <UButton
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="ghost"
          size="xs"
          :loading="loading"
          @click="load"
        />
      </div>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
    />

    <div
      v-if="loading"
      class="flex items-center justify-center py-8"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-6 animate-spin text-muted"
      />
    </div>

    <template v-else-if="!errorMessage">
      <TutorBalanceCard
        title="Баланс ученика"
        :balance="data?.balance"
      />
      <UAlert
        v-if="payments.some(item => item.is_expired || isTutorPaymentExpired(item.valid_until))"
        color="warning"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        title="Срок оплаты истёк"
        description="Проверьте настройку поведения для истёкших оплат в кабинете репетитора."
      />

      <div
        v-if="!hasRows"
        class="py-6 text-center"
      >
        <UIcon
          name="i-lucide-wallet"
          class="mx-auto size-8 text-dimmed"
        />
        <p class="mt-2 font-medium text-highlighted">
          Занятий, оплат и ДЗ пока нет
        </p>
        <UButton
          label="Добавить оплату"
          :to="paymentLink"
          icon="i-lucide-plus"
          color="primary"
          size="xs"
          class="mt-3"
        />
      </div>

      <div
        v-else
        class="grid gap-4 lg:grid-cols-3"
      >
        <div class="space-y-2">
          <h3 class="font-semibold text-highlighted">
            Последние занятия
          </h3>
          <p
            v-if="!lessons.length"
            class="text-sm text-muted"
          >
            Занятий пока нет.
          </p>
          <div
            v-for="lesson in lessons"
            :key="lesson.id"
            class="rounded-xl border border-slate-200 bg-slate-50 p-2 text-sm"
          >
            <p>{{ formatDateTime(lesson.starts_at) }}</p>
            <p class="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>{{ TUTOR_LESSON_STATUS_OPTIONS.find(item => item.value === lesson.status)?.label ?? lesson.status }}</span>
              <span v-if="lesson.topic">· {{ lesson.topic }}</span>
            </p>
          </div>
          <UButton
            :to="lessonLink"
            label="Все занятия"
            icon="i-lucide-arrow-right"
            color="neutral"
            variant="ghost"
            size="xs"
          />
        </div>

        <div class="space-y-2">
          <h3 class="font-semibold text-highlighted">
            Последние оплаты
          </h3>
          <p
            v-if="!payments.length"
            class="text-sm text-muted"
          >
            Оплат пока нет.
          </p>
          <div
            v-for="payment in payments"
            :key="payment.id"
            class="rounded-xl border border-slate-200 bg-slate-50 p-2 text-sm"
          >
            <p class="flex flex-wrap items-center gap-2">
              <span>{{ payment.paid_at?.slice(0, 10) }} · {{ payment.lessons_count }} занятий</span>
              <UBadge
                v-if="payment.is_expired || isTutorPaymentExpired(payment.valid_until)"
                label="Истёк"
                color="warning"
                variant="subtle"
                size="xs"
              />
            </p>
            <p class="mt-1 truncate text-xs text-slate-500">
              {{ tutorTargetLabel(payment) }}
              <template v-if="payment.package_name">
                · {{ payment.package_name }}
              </template>
            </p>
          </div>
          <UButton
            :to="tutorDeepLink('payments', { studentId: props.studentId })"
            label="Все оплаты"
            icon="i-lucide-arrow-right"
            color="neutral"
            variant="ghost"
            size="xs"
          />
        </div>

        <div class="space-y-2">
          <h3 class="font-semibold text-highlighted">
            Домашние задания
          </h3>
          <p
            v-if="!homework.length"
            class="text-sm text-muted"
          >
            ДЗ пока нет.
          </p>
          <div
            v-for="item in homework"
            :key="item.id"
            class="rounded-xl border border-slate-200 bg-slate-50 p-2 text-sm"
          >
            <p class="line-clamp-2">
              {{ item.text }}
            </p>
            <p class="mt-1 text-xs text-slate-500">
              {{ TUTOR_HOMEWORK_STATUS_OPTIONS.find(option => option.value === item.status)?.label ?? item.status }}
              <template v-if="item.due_at">
                · до {{ formatDateTime(item.due_at) }}
              </template>
            </p>
          </div>
          <UButton
            :to="homeworkLink"
            label="Все ДЗ"
            icon="i-lucide-arrow-right"
            color="neutral"
            variant="ghost"
            size="xs"
          />
        </div>
      </div>
    </template>
  </section>
</template>
