<script setup lang="ts">
import type { GroupJournal, GroupJournalLesson, GroupJournalRecord, GroupResponse } from '~/types/api'
import { presentHomeworkStatus } from '~/utils/attemptStats'
import { formatDateTime } from '~/utils/datetime'
import { defaultJournalPeriod } from '~/utils/studentJournal'

definePageMeta({ title: 'Журнал', roles: ['teacher', 'admin'] })

const groupsApi = useGroupsApi()
const reportsApi = useStudentReportsApi()
const toast = useToast()
const route = useRoute()
const router = useRouter()

const groups = ref<GroupResponse[]>([])
const selectedGroupId = ref<number | undefined>(undefined)
const journal = ref<GroupJournal | null>(null)
const loadingGroups = ref(false)
const loadingJournal = ref(false)
const error = ref('')
const savingKey = ref('')

const { from: defaultFrom, to: defaultTo } = defaultJournalPeriod()
const dateFrom = ref<string>((route.query.date_from as string) || defaultFrom)
const dateTo = ref<string>((route.query.date_to as string) || defaultTo)

const attendanceOptions = [
  { label: 'Был', value: 'present' },
  { label: 'Не был', value: 'absent' },
  { label: 'Опоздал', value: 'late' },
  { label: 'Ув. причина', value: 'excused' }
]

const groupOptions = computed(() => groups.value.map(g => ({ label: g.name, value: g.id })))

const recordsMap = computed(() => {
  const map = new Map<string, GroupJournalRecord>()
  for (const r of journal.value?.records || []) {
    map.set(recordKey(r.student_id, r.calendar_event_id, r.occurrence_start), r)
  }
  return map
})

const homeworkByLesson = computed(() => {
  const map = new Map<string, typeof journal.value extends null ? never : NonNullable<GroupJournal['homework']>>()
  for (const hw of journal.value?.homework || []) {
    const key = lessonKey(hw.event_id, hw.occurrence_start)
    const list = map.get(key) || []
    list.push(hw)
    map.set(key, list)
  }
  return map
})

const homeworkStatusMap = computed(() => {
  const map = new Map<string, NonNullable<GroupJournal['homework_status']>[number]>()
  for (const s of journal.value?.homework_status || []) {
    map.set(`${s.homework_id}:${s.student_id}`, s)
  }
  return map
})

function recordKey(studentId: string, eventId: number, occurrenceStart: string) {
  return `${studentId}:${eventId}:${occurrenceStart}`
}
function lessonKey(eventId: number, occurrenceStart: string) {
  return `${eventId}:${occurrenceStart}`
}

function getRecord(studentId: string, lesson: GroupJournalLesson) {
  return recordsMap.value.get(recordKey(studentId, lesson.event_id, lesson.original_occurrence_start))
}

function getAttendance(studentId: string, lesson: GroupJournalLesson) {
  return getRecord(studentId, lesson)?.attendance || 'present'
}

function getGrade(studentId: string, lesson: GroupJournalLesson) {
  const grade = getRecord(studentId, lesson)?.grade
  return grade == null ? '' : String(grade)
}

function lessonHomeworkEntries(studentId: string, lesson: GroupJournalLesson) {
  const items = homeworkByLesson.value.get(lessonKey(lesson.event_id, lesson.original_occurrence_start)) || []
  return items.flatMap((hw) => {
    const status = homeworkStatusMap.value.get(`${hw.id}:${studentId}`)
    if (!status) {
      return []
    }
    return [{
      homework: hw,
      status,
      view: presentHomeworkStatus(status)
    }]
  })
}

function lessonHomeworkSummary(studentId: string, lesson: GroupJournalLesson) {
  const entries = lessonHomeworkEntries(studentId, lesson)
  if (!entries.length) return null
  let solved = 0
  let total = 0
  let completed = 0
  for (const entry of entries) {
    solved += entry.status.solved_tasks
    total += entry.status.total_tasks
    if (entry.view.submitted) completed += 1
  }
  return { count: entries.length, solved, total, completed }
}

async function loadGroups() {
  loadingGroups.value = true
  error.value = ''
  try {
    groups.value = await groupsApi.list()
    const fromQuery = Number(route.query.group_id)
    if (!selectedGroupId.value) {
      selectedGroupId.value = Number.isFinite(fromQuery) && fromQuery > 0 ? fromQuery : groups.value[0]?.id
    }
  } catch (e) {
    error.value = apiErrorMessage(e, 'Не удалось загрузить группы')
  } finally {
    loadingGroups.value = false
  }
}

async function loadJournal() {
  if (!selectedGroupId.value) {
    journal.value = null
    return
  }
  loadingJournal.value = true
  error.value = ''
  try {
    journal.value = await groupsApi.journal(selectedGroupId.value, dateFrom.value, dateTo.value)
    await router.replace({ query: { ...route.query, group_id: String(selectedGroupId.value), date_from: dateFrom.value, date_to: dateTo.value } })
  } catch (e) {
    error.value = apiErrorMessage(e, 'Не удалось загрузить журнал')
  } finally {
    loadingJournal.value = false
  }
}

async function saveCell(studentId: string, lesson: GroupJournalLesson, attendance: string, gradeRaw: string) {
  const key = recordKey(studentId, lesson.event_id, lesson.original_occurrence_start)
  savingKey.value = key
  try {
    const grade = gradeRaw === '' ? null : Number(gradeRaw)
    const normalizedGrade = Number.isFinite(grade as number) ? grade : null
    await reportsApi.lesson(studentId, lesson.event_id, {
      occurrence_start: lesson.original_occurrence_start,
      attendance: attendance as 'present' | 'absent' | 'late' | 'excused',
      grade: normalizedGrade
    })
    if (journal.value) {
      const existing = journal.value.records.find(r => recordKey(r.student_id, r.calendar_event_id, r.occurrence_start) === key)
      if (existing) {
        existing.attendance = attendance as GroupJournalRecord['attendance']
        existing.grade = normalizedGrade
      } else {
        journal.value.records.push({
          student_id: studentId,
          calendar_event_id: lesson.event_id,
          occurrence_start: lesson.original_occurrence_start,
          attendance: attendance as GroupJournalRecord['attendance'],
          grade: normalizedGrade
        })
      }
    }
    toast.add({ title: 'Сохранено', color: 'success' })
  } catch (e) {
    toast.add({ title: 'Не удалось сохранить', description: apiErrorMessage(e), color: 'error' })
  } finally {
    savingKey.value = ''
  }
}

function onAttendanceChange(studentId: string, lesson: GroupJournalLesson, value: string) {
  void saveCell(studentId, lesson, value, getGrade(studentId, lesson))
}

function onGradeChange(studentId: string, lesson: GroupJournalLesson, value: string) {
  void saveCell(studentId, lesson, getAttendance(studentId, lesson), value)
}

onMounted(async () => {
  await loadGroups()
  await loadJournal()
})

watch(selectedGroupId, () => {
  if (selectedGroupId.value) void loadJournal()
})
</script>

<template>
  <UDashboardPanel>
    <template #header>
      <UDashboardNavbar title="Журнал">
        <template #leading>
          <UDashboardSidebarCollapse />
        </template>
      </UDashboardNavbar>
    </template>

    <template #body>
      <div class="space-y-4 rounded-2xl border border-slate-200 bg-white p-4 text-slate-900 shadow-sm">
        <div class="flex flex-wrap items-end gap-3">
          <UFormField
            label="Группа"
            class="min-w-56 text-slate-700"
          >
            <USelect
              v-model="selectedGroupId"
              :items="groupOptions"
              value-key="value"
              label-key="label"
              placeholder="Выберите группу"
              :loading="loadingGroups"
            />
          </UFormField>
          <UFormField
            label="С"
            class="text-slate-700"
          >
            <UInput
              v-model="dateFrom"
              type="date"
              color="neutral"
              variant="outline"
            />
          </UFormField>
          <UFormField
            label="По"
            class="text-slate-700"
          >
            <UInput
              v-model="dateTo"
              type="date"
              color="neutral"
              variant="outline"
            />
          </UFormField>
          <UButton
            label="Показать"
            icon="i-lucide-calendar-search"
            :loading="loadingJournal"
            :disabled="!selectedGroupId"
            @click="loadJournal"
          />
        </div>

        <p class="text-sm text-slate-600">
          Отмечайте посещаемость и оценку за занятие. Для отчёта родителю откройте личное дело ученика.
          Статус ДЗ считается по количеству решённых заданий (дата занятия в календаре — срок):
          черновик тренажёра учитывается как прогресс/выполнение, но помечается как незавершённый;
          live-only проверочная/станция КЕГЭ не засчитывается как сданное ДЗ.
        </p>

        <UAlert
          v-if="error"
          color="error"
          variant="soft"
          :description="error"
        />

        <div
          v-if="loadingJournal"
          class="text-sm text-slate-500"
        >
          Загрузка журнала...
        </div>

        <div
          v-else-if="journal"
          class="space-y-3"
        >
          <div class="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span class="font-medium text-slate-900">{{ journal.group.name }}</span>
            <span>·</span>
            <span>Учеников: {{ journal.students.length }}</span>
            <span>·</span>
            <span>Занятий в периоде: {{ journal.lessons.length }}</span>
            <span>·</span>
            <span>Шкала оценок: {{ journal.scale.min_value }}–{{ journal.scale.max_value }}</span>
          </div>

          <div
            v-if="!journal.students.length"
            class="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600"
          >
            В группе пока нет учеников.
          </div>

          <div
            v-else
            class="overflow-x-auto rounded-xl border border-slate-200"
          >
            <table class="min-w-full border-collapse text-sm">
              <thead class="bg-slate-50">
                <tr>
                  <th class="sticky left-0 z-10 border-b border-r border-slate-200 bg-slate-50 px-3 py-2 text-left font-semibold text-slate-700">
                    Ученик
                  </th>
                  <th
                    v-for="lesson in journal.lessons"
                    :key="lessonKey(lesson.event_id, lesson.original_occurrence_start)"
                    class="min-w-44 border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-700"
                  >
                    <div>{{ formatDateTime(lesson.occurrence_start) }}</div>
                    <div class="text-xs font-normal text-slate-500">
                      {{ lesson.title }}
                    </div>
                  </th>
                  <th class="border-b border-slate-200 px-3 py-2 text-left font-semibold text-slate-700">
                    Личное дело
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="student in journal.students"
                  :key="student.id"
                  class="align-top"
                >
                  <td class="sticky left-0 z-10 border-b border-r border-slate-200 bg-white px-3 py-2 font-medium text-slate-900">
                    {{ student.username }}
                  </td>
                  <td
                    v-for="lesson in journal.lessons"
                    :key="recordKey(student.id, lesson.event_id, lesson.original_occurrence_start)"
                    class="border-b border-r border-slate-200 px-2 py-2"
                  >
                    <div class="space-y-2">
                      <select
                        class="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                        :value="getAttendance(student.id, lesson)"
                        :disabled="savingKey === recordKey(student.id, lesson.event_id, lesson.original_occurrence_start)"
                        @change="onAttendanceChange(student.id, lesson, ($event.target as HTMLSelectElement).value)"
                      >
                        <option
                          v-for="opt in attendanceOptions"
                          :key="opt.value"
                          :value="opt.value"
                        >
                          {{ opt.label }}
                        </option>
                      </select>
                      <input
                        class="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                        type="number"
                        :min="journal.scale.min_value"
                        :max="journal.scale.max_value"
                        placeholder="Оценка"
                        :value="getGrade(student.id, lesson)"
                        :disabled="savingKey === recordKey(student.id, lesson.event_id, lesson.original_occurrence_start)"
                        @change="onGradeChange(student.id, lesson, ($event.target as HTMLInputElement).value)"
                      >
                      <div
                        v-if="lessonHomeworkSummary(student.id, lesson)"
                        class="rounded bg-slate-50 px-2 py-1 text-[11px] text-slate-600"
                      >
                        <div>ДЗ: {{ lessonHomeworkSummary(student.id, lesson)?.completed }}/{{ lessonHomeworkSummary(student.id, lesson)?.count }}</div>
                        <div>
                          Решено задач: {{ lessonHomeworkSummary(student.id, lesson)?.solved }}/{{ lessonHomeworkSummary(student.id, lesson)?.total || '—' }}
                        </div>
                        <ul class="mt-1 space-y-1">
                          <li
                            v-for="entry in lessonHomeworkEntries(student.id, lesson)"
                            :key="`${entry.homework.id}-${student.id}`"
                            class="flex flex-wrap items-center gap-1"
                          >
                            <span class="font-medium text-slate-700">{{ entry.homework.title || `ДЗ #${entry.homework.id}` }}</span>
                            <UBadge
                              :label="entry.view.label"
                              :color="entry.view.color"
                              variant="subtle"
                              size="xs"
                              :title="entry.view.title"
                            />
                            <span
                              v-if="entry.status.is_draft"
                              class="text-slate-500"
                              title="Попытка не завершена физически (finished_at отсутствует)"
                            >не завершено</span>
                          </li>
                        </ul>
                      </div>
                    </div>
                  </td>
                  <td class="border-b border-slate-200 px-3 py-2">
                    <UButton
                      :to="`/dashboard/students/${student.id}`"
                      label="Открыть"
                      size="xs"
                      color="neutral"
                      variant="outline"
                      icon="i-lucide-user-round"
                    />
                  </td>
                </tr>
                <tr v-if="!journal.lessons.length">
                  <td
                    :colspan="2"
                    class="px-3 py-4 text-sm text-slate-500"
                  >
                    В выбранном периоде нет занятий группы. Выберите другой период или создайте занятия в календаре.
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div
          v-else-if="!loadingGroups"
          class="text-sm text-slate-500"
        >
          Выберите группу, чтобы открыть журнал.
        </div>
      </div>
    </template>
  </UDashboardPanel>
</template>
