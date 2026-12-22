<script setup lang="ts">
import type {
  GroupResponse,
  TutorHomeworkFilters,
  TutorLesson,
  TutorPackage,
  TutorPaymentsFilters,
  TutorTab,
  TutorLessonsFilters,
  TutorBalance
} from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import TutorBalanceCard from '~/components/tutor/TutorBalanceCard.vue'
import TutorHomeworkTab from '~/components/tutor/TutorHomeworkTab.vue'
import TutorLessonsTab from '~/components/tutor/TutorLessonsTab.vue'
import TutorPackagesTab from '~/components/tutor/TutorPackagesTab.vue'
import TutorPaymentsTab from '~/components/tutor/TutorPaymentsTab.vue'
import TutorSettingsTab from '~/components/tutor/TutorSettingsTab.vue'
import {
  defaultTutorHomeworkFilters,
  defaultTutorLessonsFilters,
  defaultTutorPaymentsFilters,
  resolveTutorTab,
  TUTOR_TABS,
  tutorTargetKey
} from '~/utils/tutor'

/**
 * Кабинет репетитора: вкладки хранятся в query, фильтры — в состоянии страницы.
 * Фильтр цели сохраняется при переключении вкладок и после операций CRUD.
 */
definePageMeta({ title: 'Кабинет репетитора', roles: ['teacher', 'admin'] })

const route = useRoute()
const router = useRouter()
const api = useTutorApi()
const usersApi = useUsersApi()
const groupsApi = useGroupsApi()

const activeTab = ref<TutorTab>(resolveTutorTab(route.query.tab))
const students = ref<{ id: string, username: string }[]>([])
const groups = ref<GroupResponse[]>([])
const packages = ref<TutorPackage[]>([])
const allLessons = ref<TutorLesson[]>([])
const directoryError = ref('')

const lessonsFilters = ref<TutorLessonsFilters>(defaultTutorLessonsFilters())
const paymentsFilters = ref<TutorPaymentsFilters>(defaultTutorPaymentsFilters())
const homeworkFilters = ref<TutorHomeworkFilters>(defaultTutorHomeworkFilters())

const autoCreate = ref(false)
const balanceLoading = ref(false)
const selectedBalance = ref<TutorBalance | null>(null)

const initialStudentId = computed(() => String(route.query.student_id ?? '') || undefined)
const initialGroupId = computed(() => {
  const value = Number(route.query.group_id)
  return Number.isFinite(value) && value > 0 ? value : undefined
})

const goalKey = computed(() => tutorTargetKey({
  student_id: lessonsFilters.value.studentId,
  group_id: lessonsFilters.value.groupId
}))

const balanceTitle = computed(() => {
  if (goalKey.value.startsWith('group:')) {
    const group = groups.value.find(item => item.id === lessonsFilters.value.groupId)
    return `Баланс группы «${group?.name ?? lessonsFilters.value.groupId}»`
  }
  if (goalKey.value.startsWith('student:')) {
    const student = students.value.find(item => item.id === lessonsFilters.value.studentId)
    return `Баланс ученика ${student?.username ?? lessonsFilters.value.studentId}`
  }
  return ''
})

async function loadDirectory() {
  directoryError.value = ''
  try {
    const [userList, groupList, packageList, lessonList] = await Promise.all([
      usersApi.list({ role: 'student', limit: 200 }),
      groupsApi.list(),
      api.packages(true),
      api.lessons(defaultTutorLessonsFilters()).catch(() => [] as TutorLesson[])
    ])
    students.value = userList.items.map(user => ({ id: user.id, username: user.username }))
    groups.value = groupList
    packages.value = packageList
    allLessons.value = lessonList
  } catch (err) {
    directoryError.value = apiErrorMessage(err, 'Не удалось загрузить учеников, группы и пакеты')
  }
}

/** Баланс цели, выбранной фильтром, обновляется после каждой операции. */
async function loadSelectedBalance() {
  if (!goalKey.value) {
    selectedBalance.value = null
    return
  }
  balanceLoading.value = true
  try {
    selectedBalance.value = goalKey.value.startsWith('group:')
      ? await api.groupBalance(lessonsFilters.value.groupId as number)
      : await api.studentBalance(lessonsFilters.value.studentId)
  } catch {
    selectedBalance.value = null
  } finally {
    balanceLoading.value = false
  }
}

async function onChanged() {
  await Promise.all([
    loadDirectory(),
    loadSelectedBalance()
  ])
}

function setTab(value: string | number) {
  const tab = resolveTutorTab(value)
  activeTab.value = tab
  void router.replace({ query: { ...route.query, tab } })
}

watch(() => route.query.tab, (value) => {
  const tab = resolveTutorTab(value)
  if (tab !== activeTab.value) {
    activeTab.value = tab
  }
})

watch(goalKey, () => {
  void loadSelectedBalance()
})

onMounted(async () => {
  if (initialStudentId.value) {
    lessonsFilters.value.studentId = initialStudentId.value
    paymentsFilters.value.studentId = initialStudentId.value
    homeworkFilters.value.studentId = initialStudentId.value
  }
  if (initialGroupId.value != null) {
    lessonsFilters.value.groupId = initialGroupId.value
    paymentsFilters.value.groupId = initialGroupId.value
    homeworkFilters.value.groupId = initialGroupId.value
  }
  if (route.query.tab !== activeTab.value) {
    await router.replace({ query: { ...route.query, tab: activeTab.value } })
  }
  await loadDirectory()
  await loadSelectedBalance()
  if (route.query.create === '1') {
    autoCreate.value = true
    await nextTick()
    autoCreate.value = false
    const { create: _create, ...rest } = route.query
    await router.replace({ query: rest })
  }
})
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Кабинет репетитора
        </h1>
        <p class="mt-1 text-sm text-muted">
          Занятия, оплаты, абонементы и домашние задания без календарной сетки.
        </p>
      </div>
      <UButton
        label="Обновить"
        icon="i-lucide-refresh-cw"
        color="neutral"
        variant="soft"
        @click="onChanged"
      />
    </div>

    <UTabs
      :model-value="activeTab"
      :items="TUTOR_TABS"
      :content="false"
      color="primary"
      variant="pill"
      class="max-w-full overflow-x-auto"
      @update:model-value="setTab"
    />

    <UAlert
      v-if="directoryError"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="directoryError"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: loadDirectory }]"
    />

    <TutorBalanceCard
      v-if="balanceTitle"
      :title="balanceTitle"
      :balance="selectedBalance"
      :loading="balanceLoading"
    />

    <TutorLessonsTab
      v-if="activeTab === 'lessons'"
      v-model:filters="lessonsFilters"
      :students="students"
      :groups="groups"
      :initial-student-id="initialStudentId"
      :initial-group-id="initialGroupId"
      :auto-create="autoCreate && activeTab === 'lessons'"
      @changed="onChanged"
    />
    <TutorPaymentsTab
      v-else-if="activeTab === 'payments'"
      v-model:filters="paymentsFilters"
      :students="students"
      :groups="groups"
      :packages="packages"
      :initial-student-id="initialStudentId"
      :initial-group-id="initialGroupId"
      :auto-create="autoCreate && activeTab === 'payments'"
      @changed="onChanged"
    />
    <TutorPackagesTab
      v-else-if="activeTab === 'packages'"
      @changed="onChanged"
    />
    <TutorHomeworkTab
      v-else-if="activeTab === 'homework'"
      v-model:filters="homeworkFilters"
      :students="students"
      :groups="groups"
      :lessons="allLessons"
      :initial-student-id="initialStudentId"
      :initial-group-id="initialGroupId"
      :auto-create="autoCreate && activeTab === 'homework'"
      @changed="onChanged"
    />
    <TutorSettingsTab v-else-if="activeTab === 'settings'" />
  </div>
</template>
