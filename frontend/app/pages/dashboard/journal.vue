<script setup lang="ts">
import type {
  GroupJournal,
  GroupJournalLesson,
  GroupJournalRecord,
  GroupResponse,
  JournalAssignmentResult,
  JournalGradeCell,
  JournalGradeColumn,
  StudentJournalTable
} from '~/types/api'
import { presentHomeworkStatus } from '~/utils/attemptStats'
import { formatDateTime } from '~/utils/datetime'
import { gradeColor } from '~/utils/gradeColor'
import { defaultJournalPeriod } from '~/utils/studentJournal'

definePageMeta({ title: 'Журнал', roles: ['teacher', 'admin'] })

const groupsApi = useGroupsApi()
const reportsApi = useStudentReportsApi()
const assignmentsApi = useAssignmentsApi()
const toast = useToast()
const route = useRoute()
const router = useRouter()

type JournalMode = 'group' | 'student'
const mode = ref<JournalMode>((route.query.mode as JournalMode) === 'student' ? 'student' : 'group')

const groups = ref<GroupResponse[]>([])
const selectedGroupId = ref<number | undefined>(undefined)
const selectedStudentId = ref<string>('')
const journal = ref<GroupJournal | null>(null)
const studentJournal = ref<StudentJournalTable | null>(null)
const loadingGroups = ref(false)
const loadingJournal = ref(false)
const error = ref('')
const savingKey = ref('')

const { from: defaultFrom, to: defaultTo } = defaultJournalPeriod()
const dateFrom = ref<string>((route.query.date_from as string) || defaultFrom)
const dateTo = ref<string>((route.query.date_to as string) || defaultTo)

const scaleMin = ref(1)
const scaleMax = ref(5)
const scaleSaving = ref(false)

const attendanceOptions = [
  { label: 'Был', value: 'present' },
  { label: 'Не был', value: 'absent' },
  { label: 'Опоздал', value: 'late' },
  { label: 'Ув. причина', value: 'excused' },
  { label: 'Болел', value: 'sick' },
  { label: 'Не отмечен', value: 'not_marked' }
] as const

type AttendanceValue = typeof attendanceOptions[number]['value']

const groupOptions = computed(() => groups.value.map(g => ({ label: g.name, value: g.id })))

const studentOptions = computed(() => {
  // MVP: students from selected group if loaded, otherwise flatten all known groups' students not available here.
  // Use journal students when group selected; also keep selected.
  const list = (journal.value?.students || []).map(s => ({ label: s.username, value: s.id }))
  return list
})

const lessons = computed<GroupJournalLesson[]>(() => {
  if (mode.value === 'student') return studentJournal.value?.lessons || []
  return journal.value?.lessons || []
})

const records = computed<GroupJournalRecord[]>(() => {
  if (mode.value === 'student') return studentJournal.value?.records || []
  return journal.value?.records || []
})

const gradeColumns = computed<JournalGradeColumn[]>(() => {
  if (mode.value === 'student') return studentJournal.value?.grade_columns || []
  return journal.value?.grade_columns || []
})

const gradeCells = computed<JournalGradeCell[]>(() => {
  if (mode.value === 'student') return studentJournal.value?.grade_cells || []
  return journal.value?.grade_cells || []
})

const assignmentResults = computed<JournalAssignmentResult[]>(() => {
  if (mode.value === 'student') return studentJournal.value?.assignment_results || []
  return journal.value?.assignment_results || []
})

const activeScale = computed(() => {
  if (mode.value === 'student') return studentJournal.value?.scale || { min_value: scaleMin.value, max_value: scaleMax.value }
  return journal.value?.scale || { min_value: scaleMin.value, max_value: scaleMax.value }
})

const recordsMap = computed(() => {
  const map = new Map<string, GroupJournalRecord>()
  for (const r of records.value) {
    map.set(recordKey(r.student_id, r.calendar_event_id, r.occurrence_start), r)
  }
  return map
})

const homeworkByLesson = computed(() => {
  const map = new Map<string, NonNullable<GroupJournal['homework']>>()
  const source = mode.value === 'student' ? (studentJournal.value?.homework || []) : (journal.value?.homework || [])
  for (const hw of source) {
    const key = lessonKey(hw.event_id, hw.occurrence_start)
    const list = map.get(key) || []
    list.push(hw)
    map.set(key, list)
  }
  return map
})

const homeworkStatusMap = computed(() => {
  const map = new Map<string, NonNullable<GroupJournal['homework_status']>[number]>()
  const source = mode.value === 'student' ? (studentJournal.value?.homework_status || []) : (journal.value?.homework_status || [])
  for (const s of source) {
    map.set(`${s.homework_id}:${s.student_id}`, s)
  }
  return map
})

const columnsByLesson = computed(() => {
  const map = new Map<string, JournalGradeColumn[]>()
  for (const col of gradeColumns.value) {
    const key = lessonKey(col.event_id, col.occurrence_start)
    const list = map.get(key) || []
    list.push(col)
    map.set(key, list)
  }
  for (const list of map.values()) {
    list.sort((a, b) => (a.sort_order - b.sort_order) || a.title.localeCompare(b.title))
  }
  return map
})

const manualCellMap = computed(() => {
  const map = new Map<string, JournalGradeCell>()
  for (const cell of gradeCells.value) {
    map.set(`${cell.column_id}:${cell.student_id}`, cell)
  }
  return map
})

const assignmentResultMap = computed(() => {
  const map = new Map<string, JournalAssignmentResult>()
  for (const r of assignmentResults.value) {
    map.set(`${r.column_id}:${r.student_id}`, r)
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

function getAttendance(studentId: string, lesson: GroupJournalLesson): AttendanceValue {
  return (getRecord(studentId, lesson)?.attendance as AttendanceValue) || 'not_marked'
}

function getGrade(studentId: string, lesson: GroupJournalLesson) {
  const grade = getRecord(studentId, lesson)?.grade
  return grade == null ? '' : String(grade)
}

function attendanceClass(value: string): string {
  switch (value) {
    case 'present': return 'bg-emerald-50 text-emerald-700 border-emerald-300'
    case 'late': return 'bg-amber-50 text-amber-700 border-amber-300'
    case 'absent': return 'bg-red-50 text-red-700 border-red-300'
    case 'excused': return 'bg-sky-50 text-sky-700 border-sky-300'
    case 'sick': return 'bg-slate-100 text-slate-600 border-slate-300'
    case 'not_marked':
    default: return 'bg-white text-slate-500 border-slate-300'
  }
}

function gradeInputStyle(value: number | null, min: number, max: number) {
  const color = gradeColor(value, min, max)
  return color ? { color, borderColor: color } : undefined
}

function lessonHomeworkEntries(studentId: string, lesson: GroupJournalLesson) {
  const items = homeworkByLesson.value.get(lessonKey(lesson.event_id, lesson.original_occurrence_start)) || []
  return items.flatMap((hw) => {
    const status = homeworkStatusMap.value.get(`${hw.id}:${studentId}`)
    if (!status) return []
    return [{ homework: hw, status, view: presentHomeworkStatus(status) }]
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

function columnsForLesson(lesson: GroupJournalLesson): JournalGradeColumn[] {
  return columnsByLesson.value.get(lessonKey(lesson.event_id, lesson.original_occurrence_start)) || []
}

function manualCell(columnId: string, studentId: string): JournalGradeCell | undefined {
  return manualCellMap.value.get(`${columnId}:${studentId}`)
}

function assignmentResult(columnId: string, studentId: string): JournalAssignmentResult | undefined {
  return assignmentResultMap.value.get(`${columnId}:${studentId}`)
}

function assignmentBadge(result: JournalAssignmentResult | undefined): { label: string, color: string, title: string, styleColor?: string } {
  if (!result || result.status === 'not_started') {
    return { label: '—', color: 'text-slate-400', title: 'Нет попытки' }
  }
  if (result.status === 'in_progress') {
    return { label: result.score != null ? `${result.score}…` : 'в процессе', color: 'text-amber-600', title: 'Попытка в процессе' }
  }
  if (result.status === 'live_only') {
    return { label: 'не в статистике', color: 'text-slate-500', title: 'Live-only попытка, не учитывается в статистике' }
  }
  const score = result.score
  const max = result.max_score
  const label = score == null ? '—' : (max != null ? `${score}/${max}` : String(score))
  const pctColor = (score != null && max != null && max > 0) ? gradeColor(score, 0, max) : undefined
  return { label, color: '', title: max != null ? `Баллы: ${score ?? '—'} из ${max}` : `Баллы: ${score ?? '—'}`, ...(pctColor ? { styleColor: pctColor } : {}) }
}

function assignmentBadgeStyle(result: JournalAssignmentResult | undefined) {
  if (!result || result.status !== 'finished') return undefined
  if (result.score == null || result.max_score == null || result.max_score <= 0) return undefined
  const color = gradeColor(result.score, 0, result.max_score)
  return color ? { color, borderColor: color } : undefined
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
  loadingJournal.value = true
  error.value = ''
  try {
    if (mode.value === 'student') {
      if (!selectedStudentId.value) {
        // ensure we have group students to pick from
        if (selectedGroupId.value) {
          journal.value = await groupsApi.journal(selectedGroupId.value, dateFrom.value, dateTo.value)
          syncScale(journal.value.scale)
        }
        studentJournal.value = null
        return
      }
      studentJournal.value = await reportsApi.journalTable(selectedStudentId.value, dateFrom.value, dateTo.value)
      syncScale(studentJournal.value.scale)
      await router.replace({ query: { ...route.query, mode: 'student', group_id: selectedGroupId.value ? String(selectedGroupId.value) : undefined, student_id: selectedStudentId.value, date_from: dateFrom.value, date_to: dateTo.value } })
    } else {
      if (!selectedGroupId.value) {
        journal.value = null
        return
      }
      journal.value = await groupsApi.journal(selectedGroupId.value, dateFrom.value, dateTo.value)
      syncScale(journal.value.scale)
      // keep selected student if still in group
      if (selectedStudentId.value && !journal.value.students.some(s => s.id === selectedStudentId.value)) {
        selectedStudentId.value = ''
      }
      await router.replace({ query: { ...route.query, mode: 'group', group_id: String(selectedGroupId.value), date_from: dateFrom.value, date_to: dateTo.value } })
    }
  } catch (e) {
    error.value = apiErrorMessage(e, 'Не удалось загрузить журнал')
  } finally {
    loadingJournal.value = false
  }
}

function syncScale(scale: { min_value: number, max_value: number }) {
  scaleMin.value = scale.min_value
  scaleMax.value = scale.max_value
}

async function saveCell(studentId: string, lesson: GroupJournalLesson, attendance: string, gradeRaw: string) {
  const key = recordKey(studentId, lesson.event_id, lesson.original_occurrence_start)
  savingKey.value = key
  try {
    const grade = gradeRaw === '' ? null : Number(gradeRaw)
    const normalizedGrade = Number.isFinite(grade as number) ? grade : null
    await reportsApi.lesson(studentId, lesson.event_id, {
      occurrence_start: lesson.original_occurrence_start,
      attendance: attendance as AttendanceValue,
      grade: normalizedGrade
    })
    const targetRecords = mode.value === 'student' ? studentJournal.value?.records : journal.value?.records
    if (targetRecords) {
      const existing = targetRecords.find(r => recordKey(r.student_id, r.calendar_event_id, r.occurrence_start) === key)
      if (existing) {
        existing.attendance = attendance as GroupJournalRecord['attendance']
        existing.grade = normalizedGrade
      } else {
        targetRecords.push({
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

async function saveScale() {
  if (scaleMin.value > scaleMax.value) {
    toast.add({ title: 'Минимум не может быть больше максимума', color: 'error' })
    return
  }
  scaleSaving.value = true
  try {
    const saved = await reportsApi.saveScale(scaleMin.value, scaleMax.value)
    scaleMin.value = saved.min_value
    scaleMax.value = saved.max_value
    if (journal.value) journal.value.scale = { min_value: saved.min_value, max_value: saved.max_value }
    if (studentJournal.value) studentJournal.value.scale = { min_value: saved.min_value, max_value: saved.max_value }
    toast.add({ title: 'Шкала сохранена', color: 'success' })
  } catch (e) {
    toast.add({ title: 'Не удалось сохранить шкалу', description: apiErrorMessage(e), color: 'error' })
  } finally {
    scaleSaving.value = false
  }
}

// --- Column management ---
const columnModalOpen = ref(false)
const editingColumn = ref<JournalGradeColumn | null>(null)
const columnForm = reactive({
  event_id: 0,
  occurrence_start: '',
  title: '',
  min_value: '' as string,
  max_value: '' as string,
  source_kind: 'manual' as 'manual' | 'assignment',
  assignment_id: '' as string
})
const columnSaving = ref(false)
const assignments = ref<Array<{ id: number, title: string }>>([])
const assignmentsLoading = ref(false)

async function loadAssignments() {
  if (assignments.value.length) return
  assignmentsLoading.value = true
  try {
    const list = await assignmentsApi.list() as Array<{ id: number | string, title?: string | null, variant_title?: string | null }>
    assignments.value = (list || []).map(a => ({
      id: Number(a.id),
      title: a.title || a.variant_title || `Назначение #${a.id}`
    }))
  } catch {
    assignments.value = []
  } finally {
    assignmentsLoading.value = false
  }
}

function openCreateColumn(lesson: GroupJournalLesson) {
  editingColumn.value = null
  columnForm.event_id = lesson.event_id
  columnForm.occurrence_start = lesson.original_occurrence_start
  columnForm.title = ''
  columnForm.min_value = ''
  columnForm.max_value = ''
  columnForm.source_kind = 'manual'
  columnForm.assignment_id = ''
  columnModalOpen.value = true
}

function openEditColumn(column: JournalGradeColumn) {
  editingColumn.value = column
  columnForm.event_id = column.event_id
  columnForm.occurrence_start = column.occurrence_start
  columnForm.title = column.title
  columnForm.min_value = column.min_value == null ? '' : String(column.min_value)
  columnForm.max_value = column.max_value == null ? '' : String(column.max_value)
  columnForm.source_kind = column.source_kind
  columnForm.assignment_id = column.assignment_id == null ? '' : String(column.assignment_id)
  columnModalOpen.value = true
  if (column.source_kind === 'assignment') void loadAssignments()
}

watch(() => columnForm.source_kind, (kind) => {
  if (kind === 'assignment') void loadAssignments()
})

function parseOptInt(v: string): number | null {
  if (v === '' || v == null) return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

async function submitColumn() {
  if (!columnForm.title.trim()) {
    toast.add({ title: 'Введите название колонки', color: 'error' })
    return
  }
  const minV = parseOptInt(columnForm.min_value)
  const maxV = parseOptInt(columnForm.max_value)
  if ((minV == null) !== (maxV == null)) {
    toast.add({ title: 'Укажите и минимум, и максимум, либо оставьте оба пустыми', color: 'error' })
    return
  }
  if (minV != null && maxV != null && minV > maxV) {
    toast.add({ title: 'Минимум не может быть больше максимума', color: 'error' })
    return
  }
  const assignmentId = parseOptInt(columnForm.assignment_id)
  if (columnForm.source_kind === 'assignment' && !assignmentId) {
    toast.add({ title: 'Выберите назначение для колонки', color: 'error' })
    return
  }
  columnSaving.value = true
  try {
    if (editingColumn.value) {
      await reportsApi.updateColumn(editingColumn.value.id, {
        title: columnForm.title.trim(),
        min_value: minV,
        max_value: maxV,
        source_kind: columnForm.source_kind,
        assignment_id: columnForm.source_kind === 'assignment' ? assignmentId : null
      })
      toast.add({ title: 'Колонка обновлена', color: 'success' })
    } else {
      await reportsApi.createColumn({
        event_id: columnForm.event_id,
        occurrence_start: columnForm.occurrence_start,
        title: columnForm.title.trim(),
        min_value: minV,
        max_value: maxV,
        source_kind: columnForm.source_kind,
        assignment_id: columnForm.source_kind === 'assignment' ? assignmentId : null
      })
      toast.add({ title: 'Колонка добавлена', color: 'success' })
    }
    columnModalOpen.value = false
    await loadJournal()
  } catch (e) {
    toast.add({ title: 'Не удалось сохранить колонку', description: apiErrorMessage(e), color: 'error' })
  } finally {
    columnSaving.value = false
  }
}

async function removeColumn(column: JournalGradeColumn) {
  if (!confirm(`Удалить колонку «${column.title}»? Ручные оценки в ней будут удалены.`)) return
  try {
    await reportsApi.deleteColumn(column.id)
    toast.add({ title: 'Колонка удалена', color: 'success' })
    await loadJournal()
  } catch (e) {
    toast.add({ title: 'Не удалось удалить колонку', description: apiErrorMessage(e), color: 'error' })
  }
}

async function saveManualCell(column: JournalGradeColumn, studentId: string, raw: string) {
  const key = `cell:${column.id}:${studentId}`
  savingKey.value = key
  try {
    const value = raw === '' ? null : Number(raw)
    const normalized = Number.isFinite(value as number) ? (value as number) : null
    const res = await reportsApi.upsertManualCell(column.id, studentId, normalized)
    const target = mode.value === 'student' ? studentJournal.value?.grade_cells : journal.value?.grade_cells
    if (target) {
      const idx = target.findIndex(c => c.column_id === column.id && c.student_id === studentId)
      const next: JournalGradeCell = { column_id: column.id, student_id: studentId, value: res.value, source: 'manual', updated_at: res.updated_at }
      if (idx >= 0) target[idx] = next
      else target.push(next)
    }
    toast.add({ title: 'Оценка сохранена', color: 'success' })
  } catch (e) {
    toast.add({ title: 'Не удалось сохранить оценку', description: apiErrorMessage(e), color: 'error' })
  } finally {
    savingKey.value = ''
  }
}

function columnActions(column: JournalGradeColumn) {
  return [[
    { label: 'Изменить', icon: 'i-lucide-pencil', onSelect: () => openEditColumn(column) },
    { label: 'Удалить', icon: 'i-lucide-trash-2', color: 'error' as const, onSelect: () => void removeColumn(column) }
  ]]
}

const modeOptions = [
  { label: 'Группа', value: 'group' },
  { label: 'Ученик', value: 'student' }
]

const displayLessons = computed(() => lessons.value)

function lessonColspan(lesson: GroupJournalLesson): number {
  return 2 + columnsForLesson(lesson).length
}

onMounted(async () => {
  await loadGroups()
  if (mode.value === 'student' && route.query.student_id) {
    selectedStudentId.value = String(route.query.student_id)
    // need group journal to populate student selector
    if (selectedGroupId.value) {
      try {
        journal.value = await groupsApi.journal(selectedGroupId.value, dateFrom.value, dateTo.value)
        syncScale(journal.value.scale)
      } catch { /* ignore */ }
    }
  }
  await loadJournal()
})

watch(selectedGroupId, async () => {
  if (!selectedGroupId.value) return
  if (mode.value === 'student') {
    // reload group to refresh student picker
    try {
      journal.value = await groupsApi.journal(selectedGroupId.value, dateFrom.value, dateTo.value)
      syncScale(journal.value.scale)
      if (selectedStudentId.value && !journal.value.students.some(s => s.id === selectedStudentId.value)) {
        selectedStudentId.value = ''
      }
    } catch (e) {
      error.value = apiErrorMessage(e, 'Не удалось загрузить группу')
    }
  } else {
    await loadJournal()
  }
})

watch(mode, async () => {
  await loadJournal()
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
            label="Режим"
            class="min-w-40 text-slate-700"
          >
            <USelect
              v-model="mode"
              :items="modeOptions"
              value-key="value"
              label-key="label"
            />
          </UFormField>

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
            v-if="mode === 'student'"
            label="Ученик"
            class="min-w-56 text-slate-700"
          >
            <USelect
              v-model="selectedStudentId"
              :items="studentOptions"
              value-key="value"
              label-key="label"
              placeholder="Выберите ученика"
              :disabled="!journal?.students?.length"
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
            :disabled="mode === 'group' ? !selectedGroupId : !selectedStudentId"
            @click="loadJournal"
          />
        </div>

        <div class="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
          <div class="text-sm font-medium text-slate-700">
            Общая шкала оценок
          </div>
          <UFormField
            label="Мин"
            class="w-24 text-slate-700"
          >
            <UInput
              v-model.number="scaleMin"
              type="number"
              min="0"
              max="100"
              color="neutral"
              variant="outline"
            />
          </UFormField>
          <UFormField
            label="Макс"
            class="w-24 text-slate-700"
          >
            <UInput
              v-model.number="scaleMax"
              type="number"
              min="1"
              max="100"
              color="neutral"
              variant="outline"
            />
          </UFormField>
          <UButton
            label="Сохранить шкалу"
            variant="soft"
            :loading="scaleSaving"
            @click="saveScale"
          />
          <span class="text-xs text-slate-500">Используется по умолчанию для оценок за занятие и новых колонок.</span>
        </div>

        <p class="text-sm text-slate-600">
          Отмечайте посещаемость и оценки. Для каждого занятия можно добавить дополнительные колонки оценок (в т.ч. привязанные к назначению).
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
          v-else-if="mode === 'group' && journal"
          class="space-y-3"
        >
          <div class="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span class="font-medium text-slate-900">{{ journal.group.name }}</span>
            <span>·</span>
            <span>Ученики: {{ journal.students.length }}</span>
            <span>·</span>
            <span>Занятий в периоде: {{ journal.lessons.length }}</span>
            <span>·</span>
            <span>Шкала: {{ activeScale.min_value }}–{{ activeScale.max_value }}</span>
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
                  <th
                    rowspan="2"
                    class="sticky left-0 z-10 border-b border-r border-slate-200 bg-slate-50 px-3 py-2 text-left font-semibold text-slate-700"
                  >
                    Ученик
                  </th>
                  <th
                    v-for="lesson in displayLessons"
                    :key="`h-${lessonKey(lesson.event_id, lesson.original_occurrence_start)}`"
                    :colspan="lessonColspan(lesson)"
                    class="border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-700"
                  >
                    <div class="flex items-start justify-between gap-2">
                      <div>
                        <div>{{ formatDateTime(lesson.occurrence_start) }}</div>
                        <div class="text-xs font-normal text-slate-500">
                          {{ lesson.title }}
                        </div>
                      </div>
                      <UButton
                        size="xs"
                        color="neutral"
                        variant="ghost"
                        icon="i-lucide-plus"
                        title="Добавить колонку оценки"
                        @click="openCreateColumn(lesson)"
                      />
                    </div>
                  </th>
                  <th
                    rowspan="2"
                    class="border-b border-slate-200 px-3 py-2 text-left font-semibold text-slate-700"
                  >
                    Действия
                  </th>
                </tr>
                <tr>
                  <template
                    v-for="lesson in displayLessons"
                    :key="`h2-${lessonKey(lesson.event_id, lesson.original_occurrence_start)}`"
                  >
                    <th class="min-w-28 border-b border-r border-slate-200 px-2 py-1 text-left text-xs font-medium text-slate-600">
                      Посещ.
                    </th>
                    <th class="min-w-24 border-b border-r border-slate-200 px-2 py-1 text-left text-xs font-medium text-slate-600">
                      Оценка
                    </th>
                    <th
                      v-for="col in columnsForLesson(lesson)"
                      :key="col.id"
                      class="min-w-28 border-b border-r border-slate-200 px-2 py-1 text-left text-xs font-medium text-slate-600"
                    >
                      <div class="flex items-center gap-1">
                        <span
                          class="truncate"
                          :title="col.title + (col.source_kind === 'assignment' ? ' (назначение)' : '')"
                        >{{ col.title }}</span>
                        <UBadge
                          v-if="col.source_kind === 'assignment'"
                          label="A"
                          color="primary"
                          variant="subtle"
                          size="xs"
                          title="Привязано к назначению"
                        />
                        <UDropdownMenu :items="columnActions(col)">
                          <UButton
                            size="xs"
                            color="neutral"
                            variant="ghost"
                            icon="i-lucide-ellipsis-vertical"
                          />
                        </UDropdownMenu>
                      </div>
                    </th>
                  </template>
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
                  <template
                    v-for="lesson in displayLessons"
                    :key="`r-${student.id}-${lessonKey(lesson.event_id, lesson.original_occurrence_start)}`"
                  >
                    <td class="border-b border-r border-slate-200 px-2 py-2">
                      <div class="space-y-2">
                        <select
                          class="w-full rounded-md border px-2 py-1 text-xs"
                          :class="attendanceClass(getAttendance(student.id, lesson))"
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
                        <div
                          v-if="lessonHomeworkSummary(student.id, lesson)"
                          class="rounded bg-slate-50 px-2 py-1 text-[11px] text-slate-600"
                        >
                          <div>ДЗ: {{ lessonHomeworkSummary(student.id, lesson)?.completed }}/{{ lessonHomeworkSummary(student.id, lesson)?.count }}</div>
                          <div>Решено: {{ lessonHomeworkSummary(student.id, lesson)?.solved }}/{{ lessonHomeworkSummary(student.id, lesson)?.total || '—' }}</div>
                        </div>
                      </div>
                    </td>
                    <td class="border-b border-r border-slate-200 px-2 py-2">
                      <input
                        class="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                        type="number"
                        :min="activeScale.min_value"
                        :max="activeScale.max_value"
                        placeholder="—"
                        :value="getGrade(student.id, lesson)"
                        :disabled="savingKey === recordKey(student.id, lesson.event_id, lesson.original_occurrence_start)"
                        :style="gradeInputStyle(getRecord(student.id, lesson)?.grade ?? null, activeScale.min_value, activeScale.max_value)"
                        @change="onGradeChange(student.id, lesson, ($event.target as HTMLInputElement).value)"
                      >
                    </td>
                    <td
                      v-for="col in columnsForLesson(lesson)"
                      :key="`${col.id}-${student.id}`"
                      class="border-b border-r border-slate-200 px-2 py-2"
                    >
                      <template v-if="col.source_kind === 'manual'">
                        <input
                          class="w-full rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                          type="number"
                          :min="col.effective_min_value"
                          :max="col.effective_max_value"
                          placeholder="—"
                          :value="manualCell(col.id, student.id)?.value ?? ''"
                          :disabled="savingKey === `cell:${col.id}:${student.id}`"
                          :style="gradeInputStyle(manualCell(col.id, student.id)?.value ?? null, col.effective_min_value, col.effective_max_value)"
                          @change="saveManualCell(col, student.id, ($event.target as HTMLInputElement).value)"
                        >
                      </template>
                      <template v-else>
                        <span
                          class="inline-flex min-w-10 items-center justify-center rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-medium"
                          :style="assignmentBadgeStyle(assignmentResult(col.id, student.id))"
                          :title="assignmentBadge(assignmentResult(col.id, student.id)).title"
                        >
                          {{ assignmentBadge(assignmentResult(col.id, student.id)).label }}
                        </span>
                      </template>
                    </td>
                  </template>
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
                    colspan="2"
                    class="px-3 py-4 text-sm text-slate-500"
                  >
                    В выбранном периоде нет занятий группы. Выберите другой период или добавьте занятия в календаре.
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div
          v-else-if="mode === 'student'"
          class="space-y-3"
        >
          <div
            v-if="!selectedStudentId"
            class="rounded-lg border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600"
          >
            Выберите группу и ученика, чтобы открыть табличный журнал.
          </div>
          <template v-else-if="studentJournal">
            <div class="flex flex-wrap items-center gap-2 text-sm text-slate-600">
              <span class="font-medium text-slate-900">{{ studentJournal.student.username }}</span>
              <span>·</span>
              <span>Занятий в периоде: {{ studentJournal.lessons.length }}</span>
              <span>·</span>
              <span>Шкала: {{ activeScale.min_value }}–{{ activeScale.max_value }}</span>
            </div>

            <div class="overflow-x-auto rounded-xl border border-slate-200">
              <table class="min-w-full border-collapse text-sm">
                <thead class="bg-slate-50">
                  <tr>
                    <th class="border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-700">
                      Занятие
                    </th>
                    <th class="border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-700">
                      Посещаемость
                    </th>
                    <th class="border-b border-r border-slate-200 px-3 py-2 text-left font-semibold text-slate-700">
                      Оценка за занятие
                    </th>
                    <th class="border-b border-slate-200 px-3 py-2 text-left font-semibold text-slate-700">
                      Доп. оценки
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="lesson in displayLessons"
                    :key="`sl-${lessonKey(lesson.event_id, lesson.original_occurrence_start)}`"
                    class="align-top"
                  >
                    <td class="border-b border-r border-slate-200 px-3 py-2">
                      <div class="font-medium text-slate-900">
                        {{ formatDateTime(lesson.occurrence_start) }}
                      </div>
                      <div class="text-xs text-slate-500">
                        {{ lesson.title }}
                      </div>
                      <UButton
                        size="xs"
                        color="neutral"
                        variant="ghost"
                        icon="i-lucide-plus"
                        label="Колонка"
                        class="mt-1"
                        @click="openCreateColumn(lesson)"
                      />
                    </td>
                    <td class="border-b border-r border-slate-200 px-2 py-2">
                      <select
                        class="w-full rounded-md border px-2 py-1 text-xs"
                        :class="attendanceClass(getAttendance(selectedStudentId, lesson))"
                        :value="getAttendance(selectedStudentId, lesson)"
                        :disabled="savingKey === recordKey(selectedStudentId, lesson.event_id, lesson.original_occurrence_start)"
                        @change="onAttendanceChange(selectedStudentId, lesson, ($event.target as HTMLSelectElement).value)"
                      >
                        <option
                          v-for="opt in attendanceOptions"
                          :key="opt.value"
                          :value="opt.value"
                        >
                          {{ opt.label }}
                        </option>
                      </select>
                    </td>
                    <td class="border-b border-r border-slate-200 px-2 py-2">
                      <input
                        class="w-28 rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
                        type="number"
                        :min="activeScale.min_value"
                        :max="activeScale.max_value"
                        placeholder="—"
                        :value="getGrade(selectedStudentId, lesson)"
                        :disabled="savingKey === recordKey(selectedStudentId, lesson.event_id, lesson.original_occurrence_start)"
                        :style="gradeInputStyle(getRecord(selectedStudentId, lesson)?.grade ?? null, activeScale.min_value, activeScale.max_value)"
                        @change="onGradeChange(selectedStudentId, lesson, ($event.target as HTMLInputElement).value)"
                      >
                    </td>
                    <td class="border-b border-slate-200 px-2 py-2">
                      <div class="flex flex-wrap gap-2">
                        <div
                          v-for="col in columnsForLesson(lesson)"
                          :key="col.id"
                          class="flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1"
                        >
                          <span
                            class="max-w-28 truncate text-xs text-slate-600"
                            :title="col.title"
                          >{{ col.title }}</span>
                          <template v-if="col.source_kind === 'manual'">
                            <input
                              class="w-16 rounded border border-slate-300 bg-white px-1 py-0.5 text-xs"
                              type="number"
                              :min="col.effective_min_value"
                              :max="col.effective_max_value"
                              placeholder="—"
                              :value="manualCell(col.id, selectedStudentId)?.value ?? ''"
                              :disabled="savingKey === `cell:${col.id}:${selectedStudentId}`"
                              :style="gradeInputStyle(manualCell(col.id, selectedStudentId)?.value ?? null, col.effective_min_value, col.effective_max_value)"
                              @change="saveManualCell(col, selectedStudentId, ($event.target as HTMLInputElement).value)"
                            >
                          </template>
                          <template v-else>
                            <span
                              class="inline-flex min-w-10 items-center justify-center rounded border border-slate-200 bg-white px-1 py-0.5 text-xs font-medium"
                              :style="assignmentBadgeStyle(assignmentResult(col.id, selectedStudentId))"
                              :title="assignmentBadge(assignmentResult(col.id, selectedStudentId)).title"
                            >{{ assignmentBadge(assignmentResult(col.id, selectedStudentId)).label }}</span>
                          </template>
                          <UDropdownMenu :items="columnActions(col)">
                            <UButton
                              size="xs"
                              color="neutral"
                              variant="ghost"
                              icon="i-lucide-ellipsis-vertical"
                            />
                          </UDropdownMenu>
                        </div>
                        <span
                          v-if="!columnsForLesson(lesson).length"
                          class="text-xs text-slate-400"
                        >—</span>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="!studentJournal.lessons.length">
                    <td
                      colspan="4"
                      class="px-3 py-4 text-sm text-slate-500"
                    >
                      В выбранном периоде нет занятий ученика.
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>

        <div
          v-else-if="!loadingGroups && mode === 'group'"
          class="text-sm text-slate-500"
        >
          Выберите группу, чтобы открыть журнал.
        </div>
      </div>

      <UModal v-model:open="columnModalOpen">
        <template #content>
          <div class="space-y-4 p-4">
            <h3 class="text-lg font-semibold text-slate-900">
              {{ editingColumn ? 'Изменить колонку' : 'Новая колонка оценки' }}
            </h3>
            <UFormField
              label="Название"
              required
            >
              <UInput
                v-model="columnForm.title"
                placeholder="Например: ДЗ, Проверочная, Устный ответ"
              />
            </UFormField>
            <div class="grid grid-cols-2 gap-3">
              <UFormField label="Мин (необязательно)">
                <UInput
                  v-model="columnForm.min_value"
                  type="number"
                  placeholder="По шкале"
                />
              </UFormField>
              <UFormField label="Макс (необязательно)">
                <UInput
                  v-model="columnForm.max_value"
                  type="number"
                  placeholder="По шкале"
                />
              </UFormField>
            </div>
            <UFormField label="Источник оценки">
              <USelect
                v-model="columnForm.source_kind"
                :items="[{ label: 'Ручная оценка', value: 'manual' }, { label: 'Из назначения (авто)', value: 'assignment' }]"
                value-key="value"
                label-key="label"
              />
            </UFormField>
            <UFormField
              v-if="columnForm.source_kind === 'assignment'"
              label="Назначение"
            >
              <USelect
                v-model="columnForm.assignment_id"
                :items="assignments.map(a => ({ label: a.title, value: String(a.id) }))"
                value-key="value"
                label-key="label"
                placeholder="Выберите назначение"
                :loading="assignmentsLoading"
              />
              <p class="mt-1 text-xs text-slate-500">
                Баллы подтягиваются автоматически по последней stat-eligible попытке.
              </p>
            </UFormField>
            <div class="flex justify-end gap-2 pt-2">
              <UButton
                label="Отмена"
                color="neutral"
                variant="ghost"
                @click="columnModalOpen = false"
              />
              <UButton
                :label="editingColumn ? 'Сохранить' : 'Добавить'"
                :loading="columnSaving"
                @click="submitColumn"
              />
            </div>
          </div>
        </template>
      </UModal>
    </template>
  </UDashboardPanel>
</template>
