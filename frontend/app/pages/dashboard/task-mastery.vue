<script setup lang="ts">
import type { ChartData } from 'chart.js'
import type {
  GroupResponse,
  Subject,
  TaskMasteryNumber,
  TaskMasteryResponse,
  UserResponse
} from '~/types/api'

import { apiErrorMessage } from '~/composables/useApi'
import {
  CHART_COLORS,
  barChartOptions,
  doughnutChartOptions,
  formatPercent
} from '~/utils/charts'
import { formatDateTime } from '~/utils/datetime'
import {
  confidenceLabel,
  deltaClass,
  formatDelta,
  masteryCellClass,
  statusShares,
  summarizeMastery
} from '~/utils/mastery'
import { readStringPreference, writeStringPreference } from '~/utils/presentationSort'

definePageMeta({ title: 'Успешность по номерам заданий', roles: ['teacher', 'admin'] })

const analyticsApi = useAnalyticsApi()
const groupsApi = useGroupsApi()
const subjectsApi = useSubjectsApi()
const usersApi = useUsersApi()

const subjects = ref<Subject[]>([])
const groups = ref<GroupResponse[]>([])
const students = ref<UserResponse[]>([])

const subject = ref('')
const scope = ref<'subject' | 'group' | 'student'>('subject')
const groupId = ref<number | undefined>(undefined)
const studentId = ref<string | undefined>(undefined)
const dateFrom = ref('')
const dateTo = ref('')
const modes = ref<'both' | 'exam' | 'trainer' | 'simulation'>('both')
const includeDrafts = ref(true)
type MasterySortBy = 'delta' | 'mastery' | 'number'
const MASTERY_SORT_STORAGE_KEY = 'analytics:v1:task-mastery:numbers'
const sortBy = ref<MasterySortBy>(
  readStringPreference(MASTERY_SORT_STORAGE_KEY, ['delta', 'mastery', 'number'], 'delta') as MasterySortBy
)
watch(sortBy, value => writeStringPreference(MASTERY_SORT_STORAGE_KEY, value))
const hiddenNumbers = ref<number[]>([])
const rangeFrom = ref<number | null>(null)
const rangeTo = ref<number | null>(null)

const report = ref<TaskMasteryResponse | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const selectedNumber = ref<number | null>(null)
let requestId = 0

const subjectItems = computed(() =>
  subjects.value.map(item => ({ label: item.name, value: item.code }))
)
const groupItems = computed(() =>
  groups.value.map(item => ({ label: item.name, value: item.id }))
)
const studentItems = computed(() =>
  students.value.map(item => ({ label: item.username, value: item.id }))
)

const sortedNumbers = computed<TaskMasteryNumber[]>(() => {
  const items = [...(report.value?.numbers ?? [])]
  if (sortBy.value === 'number') {
    return items.sort((a, b) => a.task_number - b.task_number)
  }
  if (sortBy.value === 'mastery') {
    return items.sort((a, b) => a.mastery_percent - b.mastery_percent)
  }
  return items.sort((a, b) => a.delta_percent - b.delta_percent)
})

const availableNumbers = computed(() => {
  const unique = new Set((report.value?.numbers ?? []).map(item => item.task_number))
  return [...unique].sort((a, b) => a - b)
})

/** Строки таблицы с учётом выключенных пользователем номеров. */
const visibleNumbers = computed(() =>
  sortedNumbers.value.filter(item => !hiddenNumbers.value.includes(item.task_number))
)

/** Ряды для графиков: по возрастанию номера, чтобы ось была естественной. */
const numberOrderedRows = computed(() =>
  [...visibleNumbers.value].sort((a, b) => a.task_number - b.task_number)
)

const visibleTotals = computed(() => summarizeMastery(visibleNumbers.value))

const selectedRow = computed(() =>
  selectedNumber.value == null || hiddenNumbers.value.includes(selectedNumber.value)
    ? null
    : report.value?.numbers.find(item => item.task_number === selectedNumber.value) ?? null
)

function isNumberVisible(number: number): boolean {
  return !hiddenNumbers.value.includes(number)
}

function toggleNumber(number: number) {
  hiddenNumbers.value = isNumberVisible(number)
    ? [...hiddenNumbers.value, number]
    : hiddenNumbers.value.filter(item => item !== number)
}

function showAllNumbers() {
  hiddenNumbers.value = []
}

function applyRange() {
  const from = rangeFrom.value
  const to = rangeTo.value
  if (from == null || to == null) {
    return
  }
  const [start, end] = from <= to ? [from, to] : [to, from]
  hiddenNumbers.value = availableNumbers.value.filter(number => number < start || number > end)
}

// У другого предмета своя нумерация заданий — скрытые номера сбрасываем,
// чтобы не потерять часть отчёта незаметно для пользователя.
watch(subject, () => {
  hiddenNumbers.value = []
})

// При смене предмета набор номеров меняется: убираем из фильтра исчезнувшие
// номера и поправляем границы быстрого диапазона.
watch(availableNumbers, (numbers) => {
  if (!numbers.length) {
    hiddenNumbers.value = []
    rangeFrom.value = null
    rangeTo.value = null
    return
  }
  hiddenNumbers.value = hiddenNumbers.value.filter(number => numbers.includes(number))
  if (rangeFrom.value == null || !numbers.includes(rangeFrom.value)) {
    rangeFrom.value = numbers[0] ?? null
  }
  if (rangeTo.value == null || !numbers.includes(rangeTo.value)) {
    rangeTo.value = numbers[Math.min(4, numbers.length - 1)] ?? null
  }
}, { immediate: true })

const deltaScale = computed(() => {
  const max = Math.max(10, ...numberOrderedRows.value.map(row => Math.abs(row.delta_percent)))
  return Math.ceil(max / 5) * 5
})

const deltaChartData = computed<ChartData<'bar'>>(() => ({
  labels: numberOrderedRows.value.map(row => String(row.task_number)),
  datasets: [
    {
      label: 'Δ к базе, п.п.',
      data: numberOrderedRows.value.map(row => row.delta_percent),
      backgroundColor: numberOrderedRows.value.map(row =>
        row.delta_percent < 0 ? CHART_COLORS.errorSoft : CHART_COLORS.successSoft
      ),
      borderRadius: 4,
      maxBarThickness: 36
    }
  ]
}))

const masteryChartData = computed<ChartData<'bar'>>(() => ({
  labels: numberOrderedRows.value.map(row => String(row.task_number)),
  datasets: [
    {
      label: 'mastery',
      data: numberOrderedRows.value.map(row => row.mastery_percent),
      backgroundColor: numberOrderedRows.value.map((row) => {
        if (row.mastery_percent < 40) {
          return CHART_COLORS.errorSoft
        }
        if (row.mastery_percent < 60) {
          return CHART_COLORS.warningSoft
        }
        return CHART_COLORS.successSoft
      }),
      borderRadius: 4,
      maxBarThickness: 32
    },
    {
      label: 'База предмета',
      data: numberOrderedRows.value.map(row => row.baseline_percent ?? 0),
      backgroundColor: CHART_COLORS.mutedSoft,
      borderRadius: 4,
      maxBarThickness: 32
    }
  ]
}))

const statusByNumberData = computed<ChartData<'bar'>>(() => {
  const shares = numberOrderedRows.value.map(row => statusShares([row]))
  return {
    labels: numberOrderedRows.value.map(row => String(row.task_number)),
    datasets: [
      {
        label: 'Верно',
        data: shares.map(item => item.correct),
        backgroundColor: CHART_COLORS.success,
        stack: 'status',
        maxBarThickness: 32
      },
      {
        label: 'Частично',
        data: shares.map(item => item.partial),
        backgroundColor: CHART_COLORS.warning,
        stack: 'status',
        maxBarThickness: 32
      },
      {
        label: 'Неверно',
        data: shares.map(item => item.incorrect),
        backgroundColor: CHART_COLORS.error,
        stack: 'status',
        maxBarThickness: 32
      },
      {
        label: 'На проверке',
        data: shares.map(item => item.pending),
        backgroundColor: CHART_COLORS.purple,
        stack: 'status',
        maxBarThickness: 32
      }
    ]
  }
})

const overallStatusData = computed<ChartData<'doughnut'>>(() => {
  const shares = statusShares(visibleNumbers.value)
  return {
    labels: ['Верно', 'Частично', 'Неверно', 'На проверке'],
    datasets: [
      {
        data: [shares.correct, shares.partial, shares.incorrect, shares.pending],
        backgroundColor: [
          CHART_COLORS.success,
          CHART_COLORS.warning,
          CHART_COLORS.error,
          CHART_COLORS.purple
        ],
        borderWidth: 0
      }
    ]
  }
})

const canLoad = computed(() =>
  Boolean(
    subject.value
    && (scope.value !== 'group' || groupId.value != null)
    && (scope.value !== 'student' || Boolean(studentId.value))
  )
)

async function loadReport() {
  if (!canLoad.value) {
    report.value = null
    return
  }
  const current = ++requestId
  loading.value = true
  errorMessage.value = ''
  try {
    const data = await analyticsApi.taskMastery({
      subject: subject.value,
      scope: scope.value,
      groupId: scope.value === 'group' ? groupId.value : undefined,
      studentId: scope.value === 'student' ? studentId.value : undefined,
      dateFrom: dateFrom.value || undefined,
      dateTo: dateTo.value || undefined,
      modes: modes.value === 'both' ? undefined : [modes.value],
      includeDrafts: includeDrafts.value
    })
    if (current === requestId) {
      report.value = data
      selectedNumber.value = null
    }
  } catch (error) {
    if (current === requestId) {
      errorMessage.value = apiErrorMessage(error, 'Не удалось загрузить отчёт')
      report.value = null
    }
  } finally {
    if (current === requestId) {
      loading.value = false
    }
  }
}

/** Все ученики учителя: backend отдаёт не больше 200 за запрос. */
async function loadAllStudents(): Promise<UserResponse[]> {
  const pageSize = 200
  const first = await usersApi.list({ role: 'student', limit: pageSize })
  const items = [...first.items]
  for (let offset = items.length; offset < first.total; offset += pageSize) {
    const page = await usersApi.list({ role: 'student', limit: pageSize, offset })
    if (!page.items.length) {
      break
    }
    items.push(...page.items)
  }
  return items
}

onMounted(async () => {
  try {
    const [subjectList, groupList, userList] = await Promise.all([
      subjectsApi.list(),
      groupsApi.list(),
      loadAllStudents()
    ])
    subjects.value = subjectList
    groups.value = groupList
    students.value = userList
    subject.value = subjectList[0]?.code ?? ''
  } catch (error) {
    errorMessage.value = apiErrorMessage(error, 'Не удалось загрузить справочники')
  }
  await loadReport()
})

watch(
  [subject, scope, groupId, studentId, dateFrom, dateTo, modes, includeDrafts],
  () => { void loadReport() }
)
</script>

<template>
  <div class="space-y-6">
    <div>
      <h1 class="text-2xl font-semibold text-highlighted">
        Успешность по номерам заданий
      </h1>
      <p class="mt-1 text-sm text-muted">
        Как ученики решают номера полного варианта. Учитываются завершённые попытки и
        черновики тренажёра как полноценные тренировочные наблюдения; незавершённая
        проверочная — не учитывается в статистике и в отчёт не входит. Ответы «на проверке»
        показываются отдельно и не считаются ошибкой. Слабые номера определяются по
        отставанию от уровня предмета.
      </p>
    </div>

    <UCard>
      <div class="flex flex-wrap items-end gap-3">
        <UFormField
          label="Предмет"
          class="w-full sm:w-52"
        >
          <USelectMenu
            v-model="subject"
            :items="subjectItems"
            value-key="value"
            placeholder="Предмет"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Срез"
          class="w-full sm:w-52"
        >
          <select
            v-model="scope"
            class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          >
            <option value="subject">
              Весь предмет
            </option>
            <option value="group">
              Группа
            </option>
            <option value="student">
              Ученик
            </option>
          </select>
        </UFormField>

        <UFormField
          v-if="scope === 'group'"
          label="Группа"
          class="w-full sm:w-56"
        >
          <USelectMenu
            v-model="groupId"
            :items="groupItems"
            value-key="value"
            placeholder="Выберите группу"
            class="w-full"
          />
        </UFormField>

        <UFormField
          v-if="scope === 'student'"
          label="Ученик"
          class="w-full sm:w-56"
        >
          <USelectMenu
            v-model="studentId"
            :items="studentItems"
            value-key="value"
            placeholder="Поиск ученика"
            :search-input="{ placeholder: 'Логин ученика…', variant: 'none' }"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="С"
          class="w-36"
        >
          <input
            v-model="dateFrom"
            type="date"
            class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          >
        </UFormField>
        <UFormField
          label="По"
          class="w-36"
        >
          <input
            v-model="dateTo"
            type="date"
            class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          >
        </UFormField>

        <UFormField
          label="Режим"
          class="w-full sm:w-44"
        >
          <select
            v-model="modes"
            class="w-full rounded-lg border border-default bg-default px-3 py-2 text-sm"
          >
            <option value="both">
              Все режимы
            </option>
            <option value="exam">
              Экзамен
            </option>
            <option value="trainer">
              Тренажёр
            </option>
            <option value="simulation">
              Станция КЕГЭ
            </option>
          </select>
        </UFormField>

        <label class="flex items-start gap-2 pb-2 text-sm text-default">
          <input
            v-model="includeDrafts"
            type="checkbox"
            class="mt-0.5 size-4 rounded border-default"
          >
          <span>
            Учитывать черновики тренажёра
            <span class="block text-xs text-muted">
              Незавершённая проверочная не учитывается в статистике
            </span>
          </span>
        </label>
      </div>
      <p class="mt-2 text-xs text-muted">
        {{ includeDrafts
          ? 'В расчёт входят завершённые попытки и черновики тренажёра; незавершённые проверочные не учитываются.'
          : 'В расчёт входят только физически завершённые попытки; черновики тренажёра и незавершённые проверочные не учитываются.' }}
        Незавершённая проверочная — не учитывается в статистике и не попадает в ответ никогда.
      </p>

      <div
        v-if="availableNumbers.length"
        class="mt-4 border-t border-default pt-4"
      >
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="text-xs font-medium uppercase tracking-wide text-muted">
            Номера заданий
          </div>
          <div class="flex items-center gap-3 text-xs text-muted">
            <span>Показано {{ visibleNumbers.length }} из {{ availableNumbers.length }}</span>
            <UButton
              label="Все"
              color="neutral"
              variant="ghost"
              size="xs"
              :disabled="!hiddenNumbers.length"
              @click="showAllNumbers"
            />
          </div>
        </div>
        <div class="mt-2 flex flex-wrap gap-1.5">
          <button
            v-for="number in availableNumbers"
            :key="number"
            type="button"
            class="min-w-9 rounded-md border px-2 py-1 text-xs font-medium tabular-nums transition"
            :class="isNumberVisible(number)
              ? 'border-primary bg-primary/10 text-primary'
              : 'border-default bg-default text-muted hover:bg-elevated'"
            :aria-pressed="isNumberVisible(number)"
            @click="toggleNumber(number)"
          >
            {{ number }}
          </button>
        </div>
        <div class="mt-3 flex flex-wrap items-end gap-2 text-xs text-muted">
          <span class="pb-1.5">Только диапазон:</span>
          <input
            v-model.number="rangeFrom"
            type="number"
            min="1"
            aria-label="Первый номер диапазона"
            class="w-16 rounded-md border border-default bg-default px-2 py-1.5 text-sm text-default"
          >
          <span class="pb-1.5">—</span>
          <input
            v-model.number="rangeTo"
            type="number"
            min="1"
            aria-label="Последний номер диапазона"
            class="w-16 rounded-md border border-default bg-default px-2 py-1.5 text-sm text-default"
          >
          <UButton
            label="Применить"
            color="neutral"
            variant="soft"
            size="xs"
            @click="applyRange"
          />
        </div>
      </div>
    </UCard>

    <UAlert
      v-if="errorMessage"
      color="error"
      :title="errorMessage"
    />

    <div
      v-if="loading"
      class="py-10 text-center text-sm text-muted"
    >
      Считаем отчёт…
    </div>

    <template v-else-if="report">
      <p class="text-xs text-muted">
        Режимы: {{ report.filters.modes.join(', ') }} · черновики:
        {{ report.filters.include_drafts ? 'тренажёр учитывается' : 'только завершённые' }}
        (незавершённые exam/simulation не входят) · попыток/ответов на проверке:
        {{ report.totals.pending_answers }} (отдельно, не ошибка).
      </p>
      <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Учеников в срезе
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ report.totals.students }}
          </div>
          <div class="mt-1 text-xs text-muted">
            по всему срезу
          </div>
        </UCard>
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Номеров показано
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ visibleNumbers.length }}
            <span class="text-sm font-normal text-muted">из {{ availableNumbers.length }}</span>
          </div>
        </UCard>
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Сохранённых решений
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ visibleTotals.answers }}
          </div>
        </UCard>
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Ожидают проверки
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ visibleTotals.pending }}
          </div>
        </UCard>
      </div>

      <section
        v-if="numberOrderedRows.length"
        class="space-y-3"
      >
        <div class="flex flex-wrap items-baseline justify-between gap-2">
          <h2 class="text-lg font-semibold text-highlighted">
            Графики
          </h2>
          <p class="text-xs text-muted">
            Считаются по выбранным номерам. Δ — отклонение mastery от базы предмета в п.п.
          </p>
        </div>

        <div class="grid gap-4 lg:grid-cols-2">
          <AnalyticsChartCard
            title="Отклонение от базы"
            subtitle="Столбцы ниже нуля — номера, которые решаются хуже уровня предмета."
            icon="i-lucide-trending-down"
          >
            <AnalyticsBarChart
              :data="deltaChartData"
              :options="barChartOptions({
                minY: -deltaScale,
                maxY: deltaScale,
                integerTicks: false,
                yTitle: 'Δ, п.п.'
              })"
              :height="280"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            title="Структура ответов"
            subtitle="Доли верных, частичных, неверных и непроверенных ответов по выбранным номерам."
            icon="i-lucide-chart-pie"
          >
            <AnalyticsDoughnutChart
              :data="overallStatusData"
              :options="doughnutChartOptions()"
              :height="280"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            class="lg:col-span-2"
            title="Mastery и база предмета"
            subtitle="Оценка владения номером рядом со средним уровнем предмета."
            icon="i-lucide-chart-column"
          >
            <AnalyticsBarChart
              :data="masteryChartData"
              :options="barChartOptions({
                maxY: 100,
                integerTicks: false,
                showLegend: true,
                yTitle: '%'
              })"
              :height="300"
            />
          </AnalyticsChartCard>

          <AnalyticsChartCard
            class="lg:col-span-2"
            title="Статусы ответов по номерам"
            subtitle="100% по каждому номеру: видно, где больше ошибок и где ответы ждут проверки."
            icon="i-lucide-layers"
          >
            <AnalyticsBarChart
              :data="statusByNumberData"
              :options="barChartOptions({
                stacked: true,
                maxY: 100,
                integerTicks: false,
                showLegend: true,
                yTitle: '%'
              })"
              :height="320"
            />
          </AnalyticsChartCard>
        </div>
      </section>

      <UCard>
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="text-lg font-semibold text-highlighted">
              Номера заданий
              <span
                v-if="scope === 'group' && report.scope.group_id"
                class="text-sm font-normal text-muted"
              >
                · группа «{{ groupItems.find(item => item.value === report?.scope.group_id)?.label ?? '' }}»
              </span>
              <span
                v-else-if="scope === 'student' && report.scope.student_username"
                class="text-sm font-normal text-muted"
              >
                · {{ report.scope.student_username }}
              </span>
            </h2>
            <p class="text-xs text-muted">
              mastery — оценка с учётом сложности номера и объёма данных; Δ — отставание от среднего по предмету.
            </p>
          </div>
          <select
            v-model="sortBy"
            class="rounded-lg border border-default bg-default px-3 py-2 text-sm"
          >
            <option value="delta">
              Сначала слабые (Δ)
            </option>
            <option value="mastery">
              Сначала низкий уровень
            </option>
            <option value="number">
              По номеру задания
            </option>
          </select>
        </div>

        <div
          v-if="!sortedNumbers.length"
          class="py-8 text-center text-sm text-muted"
        >
          За выбранный период сохранённых решений нет.
        </div>

        <div
          v-else-if="!visibleNumbers.length"
          class="py-8 text-center text-sm text-muted"
        >
          Все номера скрыты.
          <button
            type="button"
            class="ml-1 font-medium text-primary hover:underline"
            @click="showAllNumbers"
          >
            Показать все
          </button>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full min-w-[860px] text-sm">
            <thead>
              <tr class="border-b border-default text-left text-xs uppercase tracking-wide text-muted">
                <th class="px-2 py-2">
                  №
                </th>
                <th class="px-2 py-2 text-right">
                  Решений
                </th>
                <th class="px-2 py-2 text-right">
                  Успех (сырой)
                </th>
                <th class="px-2 py-2 text-right">
                  mastery
                </th>
                <th class="px-2 py-2 text-right">
                  База предмета
                </th>
                <th class="px-2 py-2 text-right">
                  Δ
                </th>
                <th class="px-2 py-2">
                  Данных
                </th>
                <th class="px-2 py-2 text-right">
                  Тренд
                </th>
                <th class="px-2 py-2">
                  Последнее решение
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in visibleNumbers"
                :key="row.task_number"
                class="cursor-pointer border-b border-default/60 hover:bg-elevated"
                @click="selectedNumber = row.task_number === selectedNumber ? null : row.task_number"
              >
                <td class="px-2 py-2 font-semibold text-highlighted">
                  №{{ row.task_number }}
                </td>
                <td class="px-2 py-2 text-right tabular-nums">
                  {{ row.samples }}
                  <span
                    v-if="row.pending"
                    class="text-xs text-muted"
                  >(+{{ row.pending }} на проверке)</span>
                </td>
                <td class="px-2 py-2 text-right tabular-nums">
                  {{ formatPercent(row.raw_success_percent) }}
                  <span class="block text-xs text-muted">
                    {{ row.correct }}/{{ row.correct + row.partial + row.incorrect }}
                  </span>
                </td>
                <td class="px-2 py-2 text-right">
                  <span
                    class="inline-block min-w-14 rounded px-2 py-1 text-center font-semibold tabular-nums"
                    :class="masteryCellClass(row.mastery_percent)"
                  >
                    {{ formatPercent(row.mastery_percent) }}
                  </span>
                </td>
                <td class="px-2 py-2 text-right tabular-nums text-muted">
                  {{ formatPercent(row.baseline_percent) }}
                </td>
                <td
                  class="px-2 py-2 text-right font-semibold tabular-nums"
                  :class="deltaClass(row.delta_percent)"
                >
                  {{ formatDelta(row.delta_percent) }}
                </td>
                <td class="px-2 py-2">
                  <span
                    class="text-xs"
                    :class="row.confidence === 'low' ? 'text-amber-600 dark:text-amber-400' : 'text-muted'"
                  >
                    {{ confidenceLabel(row.confidence) }} · {{ row.effective_samples }}
                  </span>
                </td>
                <td
                  class="px-2 py-2 text-right tabular-nums"
                  :class="deltaClass(row.trend_percent)"
                >
                  {{ formatDelta(row.trend_percent) }}
                </td>
                <td class="px-2 py-2 text-xs text-muted">
                  {{ formatDateTime(row.last_activity) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </UCard>

      <UCard v-if="selectedRow">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-lg font-semibold text-highlighted">
            №{{ selectedRow.task_number }}: кто отстаёт сильнее всего
          </h3>
          <span class="text-xs text-muted">{{ selectedRow.weak_students.length }} учеников с решениями</span>
        </div>
        <div
          v-if="!selectedRow.weak_students.length"
          class="mt-2 text-sm text-muted"
        >
          Нет данных по ученикам.
        </div>
        <ul
          v-else
          class="mt-3 divide-y divide-default"
        >
          <li
            v-for="student in selectedRow.weak_students"
            :key="student.student_id"
            class="flex flex-wrap items-center justify-between gap-2 py-2 text-sm"
          >
            <span class="font-medium text-default">{{ student.username }}</span>
            <span class="flex items-center gap-3 tabular-nums">
              <span class="text-muted">{{ student.samples }} решений</span>
              <span
                :class="masteryCellClass(student.mastery_percent)"
                class="rounded px-2 py-0.5 font-semibold"
              >
                {{ formatPercent(student.mastery_percent) }}
              </span>
              <span
                :class="deltaClass(student.delta_percent)"
                class="font-semibold"
              >
                {{ formatDelta(student.delta_percent) }}
              </span>
              <span class="text-xs text-muted">{{ confidenceLabel(student.confidence) }}</span>
            </span>
          </li>
        </ul>
      </UCard>

      <UCard>
        <details class="text-sm text-muted">
          <summary class="cursor-pointer font-medium text-default">
            Как считается оценка
          </summary>
          <div class="mt-3 space-y-2 leading-relaxed">
            <p>
              Каждая сохранённая строка ответа — одно решение. В успех идут баллы, поделённые на максимум
              задания (частичный балл учитывается); ответы на проверке показываются отдельно.
            </p>
            <p>
              У каждого номера есть базовый уровень — средний результат по предмету. Оценка ученика
              стягивается к базовому уровню, если решений мало: 3 верных ответа из 3 — не 100%, а результат
              чуть выше базового. Чем больше решений, тем сильнее на них опирается оценка.
            </p>
            <p>
              Старые ответы учитываются меньше свежих (вес делится пополам каждые 180 дней).
              Δ — разница оценки и базы предмета в процентных пунктах; именно по ней номера
              отсортированы по умолчанию. Интервал доверия и пометка «мало данных» защищают от ложных выводов.
            </p>
          </div>
        </details>
      </UCard>
    </template>

    <div
      v-else-if="!loading && canLoad"
      class="py-10 text-center text-sm text-muted"
    >
      Нет данных для отображения.
    </div>
  </div>
</template>
