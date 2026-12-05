<script setup lang="ts">
import type {
  GroupResponse,
  Subject,
  TaskMasteryNumber,
  TaskMasteryResponse,
  UserResponse
} from '~/types/api'

import { apiErrorMessage } from '~/composables/useApi'
import { formatPercent } from '~/utils/charts'
import { formatDateTime } from '~/utils/datetime'
import {
  confidenceLabel,
  deltaClass,
  formatDelta,
  masteryCellClass
} from '~/utils/mastery'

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
const modes = ref<'both' | 'exam' | 'trainer'>('both')
const includeDrafts = ref(true)
const sortBy = ref<'delta' | 'mastery' | 'number'>('delta')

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

const selectedRow = computed(() =>
  selectedNumber.value == null
    ? null
    : report.value?.numbers.find(item => item.task_number === selectedNumber.value) ?? null
)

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
        Как ученики решают номера полного варианта по всем сохранённым ответам — включая
        черновики и тренажёр. Слабые номера определяются по отставанию от уровня предмета.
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
          </select>
        </UFormField>

        <label class="flex items-center gap-2 pb-2 text-sm text-default">
          <input
            v-model="includeDrafts"
            type="checkbox"
            class="size-4 rounded border-default"
          >
          Включать черновики
        </label>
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
      <div class="grid gap-3 sm:grid-cols-3">
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Учеников в срезе
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ report.totals.students }}
          </div>
        </UCard>
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Сохранённых решений
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ report.totals.answers }}
          </div>
        </UCard>
        <UCard class="p-4">
          <div class="text-xs text-muted">
            Ожидают проверки
          </div>
          <div class="text-2xl font-semibold text-highlighted">
            {{ report.totals.pending_answers }}
          </div>
        </UCard>
      </div>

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
                v-for="row in sortedNumbers"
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
