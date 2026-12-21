<script setup lang="ts">
import type {
  GroupDetailResponse,
  TutorAttendanceRecord,
  TutorGroupOverviewResponse
} from '~/types/api'

import { tutorAttendanceItems, useTutorApi } from '~/composables/useTutorApi'
import TutorBalanceCard from '~/components/tutor/TutorBalanceCard.vue'
import { formatDateTime } from '~/utils/datetime'
import {
  isTutorPaymentExpired,
  TUTOR_ATTENDANCE_OPTIONS,
  TUTOR_HOMEWORK_STATUS_OPTIONS,
  TUTOR_LESSON_STATUS_OPTIONS,
  tutorDeepLink,
  tutorStatusColor
} from '~/utils/tutor'

/** Карточка группы в кабинете репетитора. Групповой баланс не умножается на участников. */
definePageMeta({ title: 'Группа репетитора', roles: ['teacher', 'admin'] })

const route = useRoute()
const api = useTutorApi()
const groupsApi = useGroupsApi()

const groupId = computed(() => Number(route.params.id ?? 0))
const group = ref<GroupDetailResponse | null>(null)
const overview = ref<TutorGroupOverviewResponse | null>(null)
const attendance = ref<Record<string, TutorAttendanceRecord[]>>({})
const loading = ref(false)
const errorMessage = ref('')

const lessons = computed(() => (overview.value?.lessons ?? []).slice(0, 10))
const payments = computed(() => (overview.value?.payments ?? []).slice(0, 10))
const homework = computed(() => (overview.value?.homework ?? []).slice(0, 10))
const hasRows = computed(() => lessons.value.length > 0 || payments.value.length > 0 || homework.value.length > 0)

const students = computed(() => group.value?.students ?? [])
const lessonsLink = tutorDeepLink('lessons', { groupId: groupId.value })
const paymentLink = tutorDeepLink('payments', { groupId: groupId.value, create: true })
const homeworkLink = tutorDeepLink('homework', { groupId: groupId.value })

function attendanceLabel(value: string): string {
  return TUTOR_ATTENDANCE_OPTIONS.find(item => item.value === value)?.label ?? value
}

function studentName(studentId: string): string {
  return students.value.find(item => item.id === studentId)?.username ?? studentId
}

async function load() {
  if (!groupId.value) return
  loading.value = true
  errorMessage.value = ''
  try {
    const [groupData, overviewData] = await Promise.all([
      groupsApi.get(groupId.value),
      api.groupOverview(groupId.value).catch(() => null)
    ])
    group.value = groupData
    overview.value = overviewData

    const rows = await Promise.all(lessons.value.map(async (lesson) => {
      const fromOverview = (overviewData?.attendance ?? []).filter(record => 'lesson_id' in record && String((record as { lesson_id?: string | number }).lesson_id) === String(lesson.id))
      if (fromOverview.length) return { id: lesson.id, items: fromOverview }
      try {
        return { id: lesson.id, items: tutorAttendanceItems(await api.attendance(lesson.id)) }
      } catch {
        return { id: lesson.id, items: [] }
      }
    }))
    attendance.value = Object.fromEntries(rows.map(item => [String(item.id), item.items]))
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить данные группы')
    group.value = null
    overview.value = null
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="space-y-2">
        <UButton
          label="К кабинету репетитора"
          icon="i-lucide-arrow-left"
          color="neutral"
          variant="ghost"
          size="xs"
          :to="tutorDeepLink('lessons')"
        />
        <h1 class="text-xl font-semibold text-highlighted">
          {{ group?.name ?? `Группа №${groupId}` }}
        </h1>
        <div
          v-if="students.length"
          class="flex flex-wrap items-center gap-2"
        >
          <UBadge
            v-for="student in students"
            :key="student.id"
            :label="student.username"
            color="neutral"
            variant="subtle"
            size="xs"
            icon="i-lucide-user-round"
          />
        </div>
      </div>
      <div class="flex flex-wrap gap-2">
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
      class="flex items-center justify-center py-16"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-7 animate-spin text-muted"
      />
    </div>

    <template v-else-if="!errorMessage">
      <TutorBalanceCard
        title="Групповой баланс (списывается целиком, на участников не делится)"
        :balance="overview?.balance"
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
        class="py-10 text-center"
      >
        <UIcon
          name="i-lucide-users-round"
          class="mx-auto size-9 text-dimmed"
        />
        <p class="mt-2 font-medium text-highlighted">
          Занятий, оплат и ДЗ группы пока нет
        </p>
        <UButton
          label="Добавить оплату"
          :to="paymentLink"
          icon="i-lucide-plus"
          color="primary"
          class="mt-3"
        />
      </div>

      <div
        v-else
        class="grid gap-4 lg:grid-cols-2"
      >
        <UCard>
          <template #header>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <h2 class="font-semibold text-highlighted">
                Занятия группы
              </h2>
              <UButton
                :to="lessonsLink"
                label="Все"
                icon="i-lucide-arrow-right"
                color="neutral"
                variant="ghost"
                size="xs"
              />
            </div>
          </template>
          <p
            v-if="!lessons.length"
            class="text-sm text-muted"
          >
            Занятий пока нет.
          </p>
          <div
            v-for="lesson in lessons"
            :key="lesson.id"
            class="space-y-2 border-t border-default py-3 first:border-0 first:pt-0"
          >
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-medium text-highlighted">{{ formatDateTime(lesson.starts_at) }}</span>
              <UBadge
                :label="TUTOR_LESSON_STATUS_OPTIONS.find(item => item.value === lesson.status)?.label ?? lesson.status"
                :color="tutorStatusColor(lesson.status)"
                variant="subtle"
                size="xs"
              />
            </div>
            <p
              v-if="lesson.topic"
              class="text-sm text-muted"
            >
              {{ lesson.topic }}
            </p>
            <div
              v-if="attendance[lesson.id]?.length"
              class="space-y-1"
            >
              <div
                v-for="row in attendance[lesson.id]"
                :key="row.student_id"
                class="flex flex-wrap items-center gap-2 text-sm"
              >
                <span class="min-w-32 truncate text-toned">{{ studentName(row.student_id) }}</span>
                <UBadge
                  :label="attendanceLabel(row.attendance)"
                  :color="row.attendance === 'был' ? 'success' : row.attendance === 'не отмечен' ? 'neutral' : 'warning'"
                  variant="subtle"
                  size="xs"
                />
                <span
                  v-if="row.comment"
                  class="text-xs text-muted"
                >{{ row.comment }}</span>
              </div>
            </div>
            <p
              v-else
              class="text-xs text-muted"
            >
              Посещаемость не заполнена.
            </p>
          </div>
        </UCard>

        <div class="space-y-4">
          <UCard>
            <template #header>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h2 class="font-semibold text-highlighted">
                  Оплаты группы
                </h2>
                <UButton
                  :to="tutorDeepLink('payments', { groupId: groupId })"
                  label="Все"
                  icon="i-lucide-arrow-right"
                  color="neutral"
                  variant="ghost"
                  size="xs"
                />
              </div>
            </template>
            <p
              v-if="!payments.length"
              class="text-sm text-muted"
            >
              Оплат пока нет.
            </p>
            <div
              v-for="payment in payments"
              :key="payment.id"
              class="flex flex-wrap items-center justify-between gap-2 border-t border-default py-2 text-sm first:border-0 first:pt-0"
            >
              <span>{{ payment.paid_at?.slice(0, 10) }} · {{ payment.lessons_count }} занятий</span>
              <div class="flex items-center gap-2">
                <UBadge
                  v-if="payment.is_expired || isTutorPaymentExpired(payment.valid_until)"
                  label="Истёк"
                  color="warning"
                  variant="subtle"
                  size="xs"
                />
                <span class="text-muted">{{ payment.package_name ?? 'Вручную' }}</span>
              </div>
            </div>
          </UCard>

          <UCard>
            <template #header>
              <div class="flex flex-wrap items-center justify-between gap-2">
                <h2 class="font-semibold text-highlighted">
                  Домашние задания
                </h2>
                <UButton
                  :to="homeworkLink"
                  label="Все"
                  icon="i-lucide-arrow-right"
                  color="neutral"
                  variant="ghost"
                  size="xs"
                />
              </div>
            </template>
            <p
              v-if="!homework.length"
              class="text-sm text-muted"
            >
              ДЗ пока нет.
            </p>
            <div
              v-for="item in homework"
              :key="item.id"
              class="flex flex-wrap items-center justify-between gap-2 border-t border-default py-2 text-sm first:border-0 first:pt-0"
            >
              <span class="min-w-0 flex-1 truncate">{{ item.text }}</span>
              <UBadge
                :label="TUTOR_HOMEWORK_STATUS_OPTIONS.find(option => option.value === item.status)?.label ?? item.status"
                color="neutral"
                variant="subtle"
                size="xs"
              />
            </div>
          </UCard>
        </div>
      </div>
    </template>
  </div>
</template>
