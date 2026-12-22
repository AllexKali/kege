<script setup lang="ts">
import type { GroupResponse,
  TutorAttendanceRecord,
  TutorLesson,
  TutorLessonCreate,
  TutorLessonStatus,
  TutorLessonType,
  TutorTargetKind
} from '~/types/api'

import { tutorAttendanceItems, useTutorApi } from '~/composables/useTutorApi'
import { formatLocalDate, localInputToUtc, utcToLocalInput } from '~/utils/datetime'
import {
  TUTOR_ATTENDANCE_OPTIONS,
  TUTOR_LESSON_STATUS_OPTIONS,
  TUTOR_LESSON_TYPE_OPTIONS,
  normalizeTutorAttendance
} from '~/utils/tutor'

/** Форма занятия: цели, тип, статус и посещаемость участников группы. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  lesson?: TutorLesson | null
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  initialStudentId?: string
  initialGroupId?: number | null
}>()

const emit = defineEmits<{ saved: [] }>()

const api = useTutorApi()
const groupsApi = useGroupsApi()
const toast = useToast()

const form = reactive({
  startsAt: '',
  durationMinutes: 60 as number | null,
  lessonType: 'репетиторское' as TutorLessonType,
  targetKind: 'group' as TutorTargetKind,
  studentId: '' as string,
  groupId: undefined as number | undefined,
  status: 'запланировано' as TutorLessonStatus,
  topic: '',
  comment: ''
})

const attendance = ref<Array<TutorAttendanceRecord & { comment: string }>>([])
const attendanceLoading = ref(false)
const saving = ref(false)
const formError = ref('')
const editScope = ref<'series' | 'occurrence'>('occurrence')
let initializing = false

const isEdit = computed(() => Boolean(props.lesson?.id))
const isGroup = computed(() => form.targetKind === 'group')
const isRecurring = computed(() => Boolean(props.lesson?.recurrence_unit))

const groupOptions = computed(() => props.groups.map(group => ({
  label: group.name,
  value: group.id
})))
const studentOptions = computed(() => props.students.map(student => ({
  label: student.username,
  value: student.id
})))

function defaultStart(): string {
  const date = new Date(Date.now() + 60 * 60 * 1000)
  const hours = String(date.getHours()).padStart(2, '0')
  const minutes = String(date.getMinutes()).padStart(2, '0')
  return `${formatLocalDate(date)}T${hours}:${minutes}`
}

/** Текущий состав группы; исторические записи при редактировании не переписываем. */
async function groupMembers(groupId: number | null | undefined): Promise<Array<TutorAttendanceRecord & { comment: string }>> {
  if (groupId == null) return []
  const detail = await groupsApi.get(groupId)
  return (detail.students ?? []).map(student => ({
    student_id: student.id,
    student_name: student.username,
    attendance: 'not_marked' as const,
    comment: ''
  }))
}

async function loadAttendance() {
  if (!isGroup.value || !open.value) {
    attendance.value = []
    return
  }
  attendanceLoading.value = true
  try {
    if (isEdit.value && props.lesson?.id) {
      const saved = tutorAttendanceItems(await api.attendance(props.lesson.id, {
        occurrence_start: props.lesson.occurrence_start ?? undefined
      }))
      attendance.value = (saved.length ? saved : await groupMembers(form.groupId))
        .map(row => ({ ...row, attendance: normalizeTutorAttendance(row.attendance as string), comment: row.comment ?? '' }))
    } else {
      attendance.value = await groupMembers(form.groupId)
    }
  } catch {
    attendance.value = await groupMembers(form.groupId).catch(() => [])
  } finally {
    attendanceLoading.value = false
  }
}

function resetForm() {
  initializing = true
  const lesson = props.lesson
  form.startsAt = lesson ? utcToLocalInput(lesson.starts_at) : defaultStart()
  form.durationMinutes = lesson?.duration_minutes ?? 60
  form.lessonType = lesson?.lesson_type ?? 'репетиторское'
  form.targetKind = lesson
    ? (lesson.group_id != null ? 'group' : 'student')
    : (
        props.initialGroupId != null ? 'group' : props.initialStudentId ? 'student' : 'group'
      )
  form.studentId = lesson?.student_id ?? props.initialStudentId ?? ''
  form.groupId = lesson?.group_id ?? props.initialGroupId ?? undefined
  form.status = lesson?.status ?? 'запланировано'
  form.topic = lesson?.topic ?? ''
  form.comment = lesson?.comment ?? ''
  editScope.value = 'occurrence'
  formError.value = ''
  initializing = false
  void loadAttendance()
}

watch(open, (value) => {
  if (value) {
    resetForm()
  }
})

watch(() => form.groupId, () => {
  if (!initializing && open.value && isGroup.value) {
    void loadAttendance()
  }
})

watch(() => form.targetKind, () => {
  if (!initializing && open.value) {
    void loadAttendance()
  }
})

/** Перенос имён участников из справочника, если бэкенд прислал только id. */
function attendanceName(row: TutorAttendanceRecord): string {
  const known = props.students.find(student => student.id === row.student_id)
  return row.student_name || known?.username || row.student_id
}

async function save() {
  formError.value = ''
  const startsAt = localInputToUtc(form.startsAt)
  if (!startsAt) {
    formError.value = 'Укажите дату и время занятия'
    return
  }
  if (isGroup.value && form.groupId == null) {
    formError.value = 'Выберите группу'
    return
  }
  if (!isGroup.value && !form.studentId) {
    formError.value = 'Выберите ученика'
    return
  }
  saving.value = true
  try {
    const body: TutorLessonCreate = {
      starts_at: startsAt,
      duration_minutes: form.durationMinutes,
      lesson_type: form.lessonType,
      student_id: isGroup.value ? null : form.studentId,
      group_id: isGroup.value ? (form.groupId ?? null) : null,
      status: form.status,
      topic: form.topic.trim() || null,
      comment: form.comment.trim() || null
    }
    const lessonId = isEdit.value && props.lesson
      ? (await api.updateLesson(props.lesson.id, body, {
          scope: isRecurring.value ? editScope.value : undefined,
          occurrence_start: props.lesson.occurrence_start ?? undefined
        })).id
      : (await api.createLesson(body)).id

    if (isGroup.value) {
      const occurrenceStart = isEdit.value ? (props.lesson?.occurrence_start ?? undefined) : undefined
      const serverRows = tutorAttendanceItems(await api.attendance(lessonId, { occurrence_start: occurrenceStart }))
      const localRows = new Map(attendance.value.map(row => [row.student_id, row]))
      const source = serverRows.length ? serverRows : attendance.value
      await api.updateAttendance(lessonId, {
        items: source.map((row) => {
          const local = localRows.get(row.student_id)
          return {
            student_id: row.student_id,
            attendance: normalizeTutorAttendance((local?.attendance ?? row.attendance) as string),
            comment: (local?.comment ?? row.comment)?.trim() || null
          }
        })
      }, { occurrence_start: occurrenceStart })
    }

    toast.add({ title: 'Занятие сохранено. Остаток пересчитан', color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    formError.value = apiErrorMessage(err, 'Не удалось сохранить занятие')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Изменить занятие' : 'Добавить занятие'"
    description="Статус занятия определяет списание; посещаемость участников группы на списание не влияет."
    :ui="{ content: 'sm:max-w-3xl' }"
  >
    <template #body>
      <UForm
        id="tutor-lesson-form"
        :state="form"
        class="space-y-4"
        @submit.prevent="save"
      >
        <UAlert
          v-if="formError"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="formError"
        />

        <UFormField
          v-if="isEdit && isRecurring"
          label="Применить изменения"
        >
          <div class="flex flex-wrap gap-2">
            <UButton
              label="Только это занятие"
              :color="editScope === 'occurrence' ? 'primary' : 'neutral'"
              :variant="editScope === 'occurrence' ? 'solid' : 'outline'"
              @click="editScope = 'occurrence'"
            />
            <UButton
              label="Всю серию"
              :color="editScope === 'series' ? 'primary' : 'neutral'"
              :variant="editScope === 'series' ? 'solid' : 'outline'"
              @click="editScope = 'series'"
            />
          </div>
        </UFormField>

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField
            label="Дата и время"
            name="startsAt"
            required
          >
            <UInput
              v-model="form.startsAt"
              type="datetime-local"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Длительность, мин"
            name="durationMinutes"
          >
            <UInput
              v-model.number="form.durationMinutes"
              type="number"
              min="1"
              max="600"
              class="w-full"
            />
          </UFormField>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField
            label="Тип"
            name="lessonType"
          >
            <USelect
              v-model="form.lessonType"
              :items="TUTOR_LESSON_TYPE_OPTIONS"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Статус"
            name="status"
          >
            <USelect
              v-model="form.status"
              :items="TUTOR_LESSON_STATUS_OPTIONS"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField label="Цель">
          <div class="flex gap-2">
            <UButton
              label="Группа"
              icon="i-lucide-users-round"
              :color="form.targetKind === 'group' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'group' ? 'solid' : 'outline'"
              @click="form.targetKind = 'group'"
            />
            <UButton
              label="Ученик"
              icon="i-lucide-user-round"
              :color="form.targetKind === 'student' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'student' ? 'solid' : 'outline'"
              @click="form.targetKind = 'student'"
            />
          </div>
        </UFormField>

        <UFormField
          v-if="isGroup"
          label="Группа"
          required
        >
          <USelectMenu
            v-model="form.groupId"
            :items="groupOptions"
            value-key="value"
            placeholder="Выберите группу"
            class="w-full"
          />
        </UFormField>
        <UFormField
          v-else
          label="Ученик"
          required
        >
          <USelectMenu
            v-model="form.studentId"
            :items="studentOptions"
            value-key="value"
            placeholder="Выберите ученика"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Тема"
          name="topic"
        >
          <UInput
            v-model="form.topic"
            placeholder="Например, разбор варианта"
            class="w-full"
          />
        </UFormField>
        <UFormField
          label="Комментарий"
          name="comment"
        >
          <UTextarea
            v-model="form.comment"
            :rows="3"
            class="w-full"
          />
        </UFormField>

        <div
          v-if="isGroup"
          class="space-y-2 rounded-xl border border-default p-3"
        >
          <div class="flex items-center justify-between gap-2">
            <p class="font-medium text-highlighted">
              Посещаемость участников
            </p>
            <UBadge
              label="Не влияет на списание"
              color="neutral"
              variant="subtle"
              size="xs"
            />
          </div>
          <div
            v-if="attendanceLoading"
            class="flex items-center justify-center py-4"
          >
            <UIcon
              name="i-lucide-loader-circle"
              class="size-5 animate-spin text-muted"
            />
          </div>
          <p
            v-else-if="!attendance.length"
            class="text-sm text-muted"
          >
            В группе пока нет участников.
          </p>
          <template v-else>
            <div
              v-for="row in attendance"
              :key="row.student_id"
              class="grid gap-2 border-t border-default pt-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)]"
            >
              <span class="truncate text-sm text-toned">{{ attendanceName(row) }}</span>
              <USelect
                v-model="row.attendance"
                :items="TUTOR_ATTENDANCE_OPTIONS"
                :aria-label="`Отметка: ${attendanceName(row)}`"
                class="w-full"
              />
              <UInput
                v-model="row.comment"
                placeholder="Комментарий"
                :aria-label="`Комментарий: ${attendanceName(row)}`"
                class="w-full"
              />
            </div>
          </template>
        </div>
        <p
          v-else
          class="text-sm text-muted"
        >
          Для индивидуального занятия отметка участника эквивалентна статусу занятия.
        </p>
      </UForm>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          label="Сохранить"
          icon="i-lucide-check"
          color="primary"
          type="submit"
          form="tutor-lesson-form"
          :loading="saving"
        />
      </div>
    </template>
  </UModal>
</template>
