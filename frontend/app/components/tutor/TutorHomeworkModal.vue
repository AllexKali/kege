<script setup lang="ts">
import type {
  AssignmentResponse,
  GroupResponse,
  TutorHomework,
  TutorHomeworkAttachment,
  TutorHomeworkStatus,
  TutorLesson
} from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import { localInputToUtc, utcToLocalInput } from '~/utils/datetime'
import { looksLikeHtml, plainTextToHtml, richTextToText } from '~/utils/richText'
import { TUTOR_HOMEWORK_STATUS_OPTIONS, tutorDateLabel, tutorTargetLabel } from '~/utils/tutor'

/** ДЗ репетитора: цель обязательна, назначение доступно только после выбора цели. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  homework?: TutorHomework | null
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  lessons: TutorLesson[]
  initialStudentId?: string
  initialGroupId?: number | null
}>()

const emit = defineEmits<{ saved: [] }>()

const api = useTutorApi()
const { downloadFile } = useApi()
const assignmentsApi = useAssignmentsApi()
const groupsApi = useGroupsApi()
const toast = useToast()

type TargetKind = 'student' | 'group'

const MAX_FILE_BYTES = 20 * 1024 * 1024

const form = reactive({
  targetKind: 'student' as TargetKind,
  studentId: '' as string,
  groupId: undefined as number | undefined,
  lessonId: undefined as string | undefined,
  text: '',
  assignmentId: undefined as number | undefined,
  dueAt: '',
  status: 'задано' as TutorHomeworkStatus,
  comment: ''
})

const assignments = ref<AssignmentResponse[]>([])
const groupMemberIds = ref<Record<number, string[]>>({})
const optionsLoading = ref(false)
const optionsLoaded = ref(false)
const saving = ref(false)
const formError = ref('')

const attachments = ref<TutorHomeworkAttachment[]>([])
const pendingFiles = ref<File[]>([])
const uploadError = ref('')
const uploading = ref(false)
const deletingAttachmentId = ref<string | null>(null)
const fileInput = ref<HTMLInputElement | null>(null)

const isEdit = computed(() => Boolean(props.homework?.id))

const studentOptions = computed(() => props.students.map(student => ({
  label: student.username,
  value: student.id
})))
const groupOptions = computed(() => props.groups.map(group => ({
  label: group.name,
  value: group.id
})))
const lessonOptions = computed(() => {
  const filtered = props.lessons.filter((lesson) => {
    if (form.targetKind === 'student') {
      return Boolean(form.studentId) && lesson.student_id === form.studentId && lesson.group_id == null
    }
    return form.groupId != null && Number(lesson.group_id) === Number(form.groupId) && lesson.student_id == null
  })
  return filtered.map(lesson => ({
    label: `${tutorDateLabel(lesson.starts_at)} — ${lesson.topic || tutorTargetLabel(lesson)}`,
    value: lesson.id
  }))
})

const assignmentOptions = computed(() => {
  if (form.targetKind === 'group') {
    if (form.groupId == null) return []
    return assignments.value
      .filter(item => Number(item.group_id ?? 0) === Number(form.groupId))
      .map(item => ({
        label: item.variant_title || `Назначение №${item.id}`,
        value: item.id
      }))
  }
  if (!form.studentId) return []
  const studentId = String(form.studentId)
  const studentGroupIds = new Set(
    Object.entries(groupMemberIds.value)
      .filter(([, ids]) => ids.includes(studentId))
      .map(([gid]) => Number(gid))
  )
  return assignments.value
    .filter(item => String(item.student_id ?? '') === studentId
      || (item.group_id != null && studentGroupIds.has(Number(item.group_id))))
    .map(item => ({
      label: item.variant_title || `Назначение №${item.id}`,
      value: item.id
    }))
})

const canPickAssignment = computed(() => {
  if (form.targetKind === 'student') return Boolean(form.studentId)
  return form.groupId != null
})

const commentEditorModel = computed({
  get: () => (looksLikeHtml(form.comment) ? form.comment : plainTextToHtml(form.comment)),
  set: (value: string) => { form.comment = value }
})

async function loadPlatformOptions() {
  if (optionsLoaded.value || optionsLoading.value) return
  optionsLoading.value = true
  try {
    const [assignmentList, ...details] = await Promise.all([
      assignmentsApi.list(),
      ...props.groups.map(group => groupsApi.get(group.id).catch(() => null))
    ])
    assignments.value = assignmentList
    const map: Record<number, string[]> = {}
    details.forEach((detail, index) => {
      const groupId = props.groups[index]?.id
      if (groupId != null && detail) {
        map[groupId] = (detail.students ?? []).map(student => student.id)
      }
    })
    groupMemberIds.value = map
    optionsLoaded.value = true
  } catch {
    // Назначения необязательны: форму можно сохранить без привязки.
  } finally {
    optionsLoading.value = false
  }
}

function resetForm() {
  const item = props.homework
  form.targetKind = item
    ? (item.group_id != null ? 'group' : 'student')
    : (props.initialGroupId != null ? 'group' : 'student')
  form.studentId = item?.student_id ?? props.initialStudentId ?? ''
  form.groupId = item?.group_id ?? props.initialGroupId ?? undefined
  form.lessonId = item?.lesson_id ?? undefined
  form.text = item?.text ?? ''
  form.assignmentId = item?.assignment_id ?? undefined
  form.dueAt = utcToLocalInput(item?.due_at)
  form.status = item?.status ?? 'задано'
  form.comment = item?.comment ?? ''
  attachments.value = [...(item?.attachments ?? [])]
  pendingFiles.value = []
  formError.value = ''
  uploadError.value = ''
}

watch(open, (value) => {
  if (!value) return
  resetForm()
  void loadPlatformOptions()
})

watch([() => form.targetKind, () => form.studentId, () => form.groupId], () => {
  // Назначение привязано к цели: при смене цели сбрасываем выбор.
  if (form.assignmentId != null) {
    const exists = assignmentOptions.value.some(option => option.value === form.assignmentId)
    if (!exists) form.assignmentId = undefined
  }
  // Занятие должно относиться к той же цели, иначе бекенд отклонит/перепутает.
  if (form.lessonId) {
    const lesson = props.lessons.find(item => item.id === form.lessonId)
    const matchesTarget = !lesson
      ? false
      : form.targetKind === 'student'
        ? Boolean(form.studentId) && lesson.student_id === form.studentId && lesson.group_id == null
        : form.groupId != null && Number(lesson.group_id) === Number(form.groupId) && lesson.student_id == null
    if (!matchesTarget) form.lessonId = undefined
  }
})

function validateFiles(files: File[]): string | null {
  for (const file of files) {
    if (file.size > MAX_FILE_BYTES) {
      return `Файл «${file.name}» больше 20 МБ`
    }
  }
  return null
}

function onFilesSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  if (!files.length) return
  const error = validateFiles(files)
  if (error) {
    uploadError.value = error
    input.value = ''
    return
  }
  uploadError.value = ''
  pendingFiles.value = [...pendingFiles.value, ...files]
  input.value = ''
}

function removePendingFile(index: number) {
  pendingFiles.value = pendingFiles.value.filter((_, i) => i !== index)
}

function fileLabel(file: { filename?: string, name?: string, size?: number }) {
  const name = file.filename ?? file.name ?? 'файл'
  const size = typeof file.size === 'number' ? ` · ${(file.size / 1024 / 1024).toFixed(1)} МБ` : ''
  return `${name}${size}`
}

async function uploadPending(homeworkId: string) {
  if (!pendingFiles.value.length) return
  uploading.value = true
  try {
    const uploaded: TutorHomeworkAttachment[] = []
    for (const file of pendingFiles.value) {
      uploaded.push(await api.uploadHomeworkAttachment(homeworkId, file))
    }
    attachments.value = [...attachments.value, ...uploaded]
    pendingFiles.value = []
  } finally {
    uploading.value = false
  }
}

async function downloadAttachment(item: TutorHomeworkAttachment) {
  try {
    await downloadFile(item.url, item.filename || 'file')
  } catch (err) {
    toast.add({ title: 'Не удалось скачать файл', description: apiErrorMessage(err), color: 'error' })
  }
}

async function removeAttachment(item: TutorHomeworkAttachment) {
  if (!props.homework?.id) return
  deletingAttachmentId.value = item.id
  try {
    await api.deleteHomeworkAttachment(props.homework.id, item.id)
    attachments.value = attachments.value.filter(a => a.id !== item.id)
    toast.add({ title: 'Файл удалён', color: 'success' })
  } catch (err) {
    toast.add({ title: 'Не удалось удалить файл', description: apiErrorMessage(err), color: 'error' })
  } finally {
    deletingAttachmentId.value = null
  }
}

async function save() {
  formError.value = ''
  uploadError.value = ''
  if (!form.text.trim()) {
    formError.value = 'Укажите текст задания'
    return
  }
  if (form.targetKind === 'student' && !form.studentId) {
    formError.value = 'Выберите ученика'
    return
  }
  if (form.targetKind === 'group' && form.groupId == null) {
    formError.value = 'Выберите группу'
    return
  }
  const fileError = validateFiles(pendingFiles.value)
  if (fileError) {
    uploadError.value = fileError
    return
  }
  saving.value = true
  try {
    const commentText = richTextToText(form.comment).trim()
    const body = {
      student_id: form.targetKind === 'student' ? form.studentId : null,
      group_id: form.targetKind === 'group' ? (form.groupId ?? null) : null,
      lesson_id: form.lessonId ?? null,
      text: form.text.trim(),
      assignment_id: form.assignmentId ?? null,
      due_at: localInputToUtc(form.dueAt),
      status: form.status,
      comment: commentText ? form.comment : null
    }
    const saved = isEdit.value && props.homework
      ? await api.updateHomework(props.homework.id, body)
      : await api.createHomework(body)

    if (pendingFiles.value.length) {
      try {
        await uploadPending(saved.id)
      } catch (err) {
        formError.value = apiErrorMessage(err, 'ДЗ сохранено, но не удалось загрузить вложения')
        // ДЗ уже сохранено — обновим список и оставим модалку открытой для повтора.
        emit('saved')
        return
      }
    }

    toast.add({ title: 'ДЗ сохранено', color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    formError.value = apiErrorMessage(err, 'Не удалось сохранить домашнее задание')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Редактировать ДЗ' : 'Добавить ДЗ'"
    description="Домашнее задание привязывается к ученику или группе. Назначение можно выбрать после указания цели."
    :ui="{ content: 'sm:max-w-3xl' }"
  >
    <template #body>
      <UForm
        id="tutor-homework-form"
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

        <UFormField label="Ученик или группа">
          <div class="flex flex-wrap gap-2">
            <UButton
              label="Ученик"
              icon="i-lucide-user-round"
              :color="form.targetKind === 'student' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'student' ? 'solid' : 'outline'"
              @click="form.targetKind = 'student'"
            />
            <UButton
              label="Группа"
              icon="i-lucide-users-round"
              :color="form.targetKind === 'group' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'group' ? 'solid' : 'outline'"
              @click="form.targetKind = 'group'"
            />
          </div>
        </UFormField>

        <USelectMenu
          v-if="form.targetKind === 'student'"
          v-model="form.studentId"
          :items="studentOptions"
          value-key="value"
          placeholder="Выберите ученика"
          class="w-full"
        />
        <USelectMenu
          v-else
          v-model="form.groupId"
          :items="groupOptions"
          value-key="value"
          placeholder="Выберите группу"
          class="w-full"
        />

        <UFormField
          label="Занятие"
          hint="необязательно"
        >
          <USelectMenu
            v-model="form.lessonId"
            :items="lessonOptions"
            value-key="value"
            clear
            placeholder="Не привязано к занятию"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Текст задания"
          required
        >
          <UTextarea
            v-model="form.text"
            :rows="3"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Назначение"
          :hint="canPickAssignment ? 'Только назначения выбранной цели' : 'Сначала выберите ученика или группу'"
        >
          <USelectMenu
            v-model="form.assignmentId"
            :items="assignmentOptions"
            value-key="value"
            :disabled="!canPickAssignment"
            :loading="optionsLoading"
            clear
            :placeholder="canPickAssignment ? 'Выберите назначение' : 'Сначала выберите цель'"
            class="w-full"
          />
        </UFormField>

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Дедлайн">
            <UInput
              v-model="form.dueAt"
              type="datetime-local"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Статус">
            <USelect
              v-model="form.status"
              :items="TUTOR_HOMEWORK_STATUS_OPTIONS"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField
          label="Комментарий"
          help="Форматирование, списки, ссылки, формулы и изображения"
        >
          <RichTextEditor
            v-model="commentEditorModel"
            :max-length="5000"
            placeholder="Комментарий к домашнему заданию"
            aria-label="Комментарий к домашнему заданию"
          />
        </UFormField>

        <div class="space-y-2 rounded-xl border border-default p-3">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <p class="font-medium text-highlighted">
              Вложения
            </p>
            <p class="text-xs text-muted">
              Несколько файлов, до 20 МБ каждый
            </p>
          </div>

          <UAlert
            v-if="uploadError"
            color="error"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="uploadError"
          />

          <div
            v-if="attachments.length"
            class="space-y-2"
          >
            <div
              v-for="item in attachments"
              :key="item.id"
              class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-default bg-elevated/40 px-3 py-2 text-sm"
            >
              <button
                type="button"
                class="min-w-0 flex-1 truncate text-left text-primary underline"
                @click="downloadAttachment(item)"
              >
                {{ fileLabel(item) }}
              </button>
              <UButton
                v-if="isEdit"
                icon="i-lucide-trash-2"
                color="error"
                variant="ghost"
                size="xs"
                :loading="deletingAttachmentId === item.id"
                aria-label="Удалить вложение"
                @click="removeAttachment(item)"
              />
            </div>
          </div>

          <div
            v-if="pendingFiles.length"
            class="space-y-2"
          >
            <div
              v-for="(file, index) in pendingFiles"
              :key="`${file.name}-${file.size}-${index}`"
              class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-dashed border-default px-3 py-2 text-sm"
            >
              <span class="min-w-0 flex-1 truncate text-toned">{{ fileLabel(file) }}</span>
              <UButton
                icon="i-lucide-x"
                color="neutral"
                variant="ghost"
                size="xs"
                aria-label="Убрать файл"
                @click="removePendingFile(index)"
              />
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2">
            <input
              ref="fileInput"
              type="file"
              multiple
              class="hidden"
              @change="onFilesSelected"
            >
            <UButton
              label="Добавить файлы"
              icon="i-lucide-paperclip"
              color="neutral"
              variant="outline"
              size="sm"
              :loading="uploading"
              @click="fileInput?.click()"
            />
            <span
              v-if="!attachments.length && !pendingFiles.length"
              class="text-xs text-muted"
            >Файлы не прикреплены.</span>
          </div>
        </div>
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
          form="tutor-homework-form"
          :loading="saving || uploading"
        />
      </div>
    </template>
  </UModal>
</template>
