<script setup lang="ts">
import type {
  AssignmentBulkCreate,
  AssignmentCreate,
  AssignmentMode,
  AssignmentResponse,
  AssignmentUpdate,
  GroupResponse,
  StudentCredentials,
  VariantResponse
} from '~/types/api'

/**
 * Модалка назначения варианта (создание) или изменения настроек (редактирование).
 *
 * При создании: выбор варианта + одной или нескольких целей (группы ИЛИ
 * ученики). Всегда: сроки, лимит попыток, показ ответов и вводного слайда.
 */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  assignment?: AssignmentResponse | null
  /** Предвыбранный вариант при открытии в режиме создания (со страницы «Варианты»). */
  initialVariantId?: number | null
}>()
const emit = defineEmits<{ saved: [AssignmentResponse] }>()

const assignmentsApi = useAssignmentsApi()
const variantsApi = useVariantsApi()
const groupsApi = useGroupsApi()
const usersApi = useUsersApi()
const toast = useToast()

const isEdit = computed(() => Boolean(props.assignment))

const variants = ref<VariantResponse[]>([])
const groups = ref<GroupResponse[]>([])
const students = ref<StudentCredentials[]>([])
const metaLoading = ref(false)

const variantId = ref<number | undefined>(undefined)
const targetType = ref<'group' | 'student'>('group')
// Можно выбрать несколько групп или учеников сразу — вариант назначается всем.
const groupIds = ref<number[]>([])
const studentIds = ref<string[]>([])

const startTime = ref('')
const softDeadline = ref('')
const deadline = ref('')
// Длительность экзамена вводится строкой, чтобы пустое поле означало
// «по предмету / крайней дате», а не 0.
const durationInput = ref<string>('')
const limitAttempts = ref(false)
const maxAttempts = ref(1)
const showAnswers = ref(true)
const showSolution = ref(false)
const solutionFromAttempt = ref(1)
const showReview = ref(true)
const allowResubmitPart2 = ref(false)
const showIntro = ref(true)
const mode = ref<AssignmentMode>('exam')
const fullSimulation = ref(false)

const loading = ref(false)
const errorMessage = ref('')

const variantItems = computed(() => variants.value.map(v => ({
  label: `${v.title} · КИМ ${v.external_kim ?? '—'} · №${v.id}`,
  value: v.id
})))

const groupItems = computed(() => groups.value.map(g => ({ label: `${g.name} · №${g.id}`, value: g.id })))
const studentItems = computed(() => students.value.map(s => ({ label: `${s.username} · №${s.id}`, value: s.id })))

const targetLabel = computed(() => {
  const a = props.assignment
  if (!a) {
    return ''
  }
  return a.group_id != null ? `Группа: ${a.group_name ?? a.group_id}` : `Ученик: ${a.student_username ?? a.student_id}`
})

// Название выбранного варианта и дата назначения / отложенного открытия.
const selectedVariant = computed(
  () => variants.value.find(item => item.id === variantId.value) ?? null
)
const variantLabel = computed(
  () => props.assignment?.variant_title ?? selectedVariant.value?.title ?? ''
)
const assignmentDateLabel = computed(() => {
  const created = props.assignment?.created_at
  return formatDateTime(created ?? new Date().toISOString())
})
const startTimeLabel = computed(() => {
  const iso = localInputToUtc(startTime.value)
  return iso ? formatDateTime(iso) : ''
})

/** Длительность экзамена из поля ввода; null — использовать значение по умолчанию. */
const durationMinutes = computed<number | null>(() => {
  const raw = String(durationInput.value ?? '').trim()
  if (!raw) {
    return null
  }
  const value = Number(raw)
  if (!Number.isFinite(value) || value < 1) {
    return null
  }
  return Math.round(value)
})

async function loadMeta() {
  metaLoading.value = true
  try {
    const [variantList, groupList, credentials] = await Promise.all([
      variantsApi.list(),
      groupsApi.list(),
      usersApi.credentials()
    ])
    variants.value = variantList.filter(variant => variant.is_published !== false)
    groups.value = groupList
    students.value = credentials.items
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить данные')
  } finally {
    metaLoading.value = false
  }
}

watch(open, (value) => {
  if (!value) {
    return
  }
  errorMessage.value = ''
  const a = props.assignment ?? null
  if (a) {
    variantId.value = a.test_template_id
    targetType.value = a.group_id != null ? 'group' : 'student'
    groupIds.value = a.group_id != null ? [a.group_id] : []
    studentIds.value = a.student_id != null ? [a.student_id] : []
    startTime.value = utcToLocalInput(a.start_time)
    softDeadline.value = utcToLocalInput(a.soft_deadline)
    deadline.value = utcToLocalInput(a.deadline)
    durationInput.value = a.duration_minutes != null ? String(a.duration_minutes) : ''
    limitAttempts.value = a.max_attempts != null
    maxAttempts.value = a.max_attempts ?? 1
    showAnswers.value = a.show_answers
    showSolution.value = a.show_solution
    solutionFromAttempt.value = a.solution_from_attempt || 1
    showReview.value = a.show_review
    allowResubmitPart2.value = a.allow_resubmit_part2
    showIntro.value = a.show_intro !== false
    mode.value = a.mode
    fullSimulation.value = a.mode === 'simulation' && a.full_simulation === true
  } else {
    variantId.value = props.initialVariantId ?? undefined
    targetType.value = 'group'
    groupIds.value = []
    studentIds.value = []
    startTime.value = ''
    softDeadline.value = ''
    deadline.value = ''
    durationInput.value = ''
    limitAttempts.value = false
    maxAttempts.value = 1
    showAnswers.value = true
    showSolution.value = false
    solutionFromAttempt.value = 1
    showReview.value = true
    allowResubmitPart2.value = false
    showIntro.value = true
    mode.value = 'exam'
    fullSimulation.value = false
    loadMeta()
  }
})

watch(mode, (value) => {
  if (value !== 'simulation') {
    fullSimulation.value = false
  }
})

function validate(startIso: string | null, softIso: string | null, deadlineIso: string | null): string | null {
  if (!isEdit.value) {
    if (variantId.value == null) {
      return 'Выберите вариант'
    }
    if (targetType.value === 'group' && !groupIds.value.length) {
      return 'Выберите хотя бы одну группу'
    }
    if (targetType.value === 'student' && !studentIds.value.length) {
      return 'Выберите хотя бы одного ученика'
    }
    if (!groups.value.length && !students.value.length) {
      return 'Сначала создайте группу или ученика'
    }
  }
  if (startIso && deadlineIso && startIso >= deadlineIso) {
    return 'Время начала доступа должно быть раньше времени окончания'
  }
  if (startIso && softIso && startIso >= softIso) {
    return 'Мягкий срок должен быть позже начала доступа'
  }
  if (softIso && deadlineIso && softIso >= deadlineIso) {
    return 'Мягкий срок должен быть раньше крайнего срока'
  }
  if (String(durationInput.value ?? '').trim() && durationMinutes.value == null) {
    return 'Длительность экзамена — целое число минут не меньше 1'
  }
  if (durationMinutes.value != null && durationMinutes.value > 10080) {
    return 'Длительность экзамена не может превышать 10080 минут (7 дней)'
  }
  return null
}

async function save() {
  errorMessage.value = ''
  const a = props.assignment ?? null
  const startIso = localInputToUtc(startTime.value)
  const softIso = localInputToUtc(softDeadline.value)
  const deadlineIso = localInputToUtc(deadline.value)

  const validationError = validate(startIso, softIso, deadlineIso)
  if (validationError) {
    errorMessage.value = validationError
    return
  }

  loading.value = true
  try {
    let result: AssignmentResponse
    if (a) {
      const body: AssignmentUpdate = {
        start_time: startIso,
        soft_deadline: softIso,
        deadline: deadlineIso,
        duration_minutes: durationMinutes.value,
        max_attempts: limitAttempts.value ? maxAttempts.value : null,
        show_answers: showAnswers.value,
        show_solution: showSolution.value,
        solution_from_attempt: solutionFromAttempt.value,
        show_review: showReview.value,
        allow_resubmit_part2: allowResubmitPart2.value,
        mode: mode.value,
        full_simulation: mode.value === 'simulation' ? fullSimulation.value : false,
        show_intro: showIntro.value
      }
      result = await assignmentsApi.update(a.id, body)
    } else {
      const body: AssignmentCreate = {
        test_template_id: variantId.value as number,
        start_time: startIso,
        soft_deadline: softIso,
        deadline: deadlineIso,
        duration_minutes: durationMinutes.value,
        max_attempts: limitAttempts.value ? maxAttempts.value : null,
        show_answers: showAnswers.value,
        show_solution: showSolution.value,
        solution_from_attempt: solutionFromAttempt.value,
        show_review: showReview.value,
        allow_resubmit_part2: allowResubmitPart2.value,
        mode: mode.value,
        full_simulation: mode.value === 'simulation' ? fullSimulation.value : false,
        show_intro: showIntro.value
      }
      if (targetType.value === 'group') {
        body.group_id = groupIds.value[0]
      } else {
        body.student_id = studentIds.value[0]
      }

      const targetsCount = targetType.value === 'group'
        ? groupIds.value.length
        : studentIds.value.length
      if (targetsCount > 1) {
        const bulk: AssignmentBulkCreate = {
          test_template_id: variantId.value as number,
          group_ids: targetType.value === 'group' ? groupIds.value : [],
          student_ids: targetType.value === 'student' ? studentIds.value : [],
          start_time: startIso,
          soft_deadline: softIso,
          deadline: deadlineIso,
          duration_minutes: durationMinutes.value,
          max_attempts: limitAttempts.value ? maxAttempts.value : null,
          show_answers: showAnswers.value,
          show_solution: showSolution.value,
          solution_from_attempt: solutionFromAttempt.value,
          show_review: showReview.value,
          allow_resubmit_part2: allowResubmitPart2.value,
          mode: mode.value,
          full_simulation: mode.value === 'simulation' ? fullSimulation.value : false,
          show_intro: showIntro.value
        }
        const bulkResult = await assignmentsApi.createBulk(bulk)
        result = bulkResult.assignments[0]!
      } else {
        result = await assignmentsApi.create(body)
      }
    }
    const count = targetType.value === 'group' ? groupIds.value.length : studentIds.value.length
    toast.add({
      title: a
        ? 'Настройки сохранены'
        : (count > 1 ? `Вариант назначен (${count})` : 'Вариант назначен'),
      color: 'success'
    })
    emit('saved', result)
    open.value = false
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить назначение')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Настройки назначения' : 'Назначить вариант'"
    :description="isEdit
      ? 'Измените сроки, лимит попыток и правила показа ответов.'
      : 'Выберите вариант, кому его назначить, и настройте сроки.'"
    :ui="{ content: 'sm:max-w-lg' }"
  >
    <template #body>
      <div class="space-y-4">
        <UAlert
          v-if="errorMessage"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="errorMessage"
        />

        <template v-if="isEdit">
          <div class="rounded-lg border border-default bg-elevated/40 p-3 text-sm">
            <p class="font-medium text-highlighted">
              {{ props.assignment?.variant_title ?? 'Вариант' }}
            </p>
            <p class="text-muted mt-1">
              {{ targetLabel }}
            </p>
            <p class="text-muted mt-1">
              Дата назначения: {{ assignmentDateLabel }}
            </p>
            <p
              v-if="startTimeLabel"
              class="text-primary mt-1"
            >
              Доступ откроется: {{ startTimeLabel }}
            </p>
          </div>
          <p class="text-xs text-muted">
            Вариант и цель назначения изменить нельзя — создайте новое назначение.
          </p>
        </template>

        <template v-else>
          <UFormField
            label="Вариант (КИМ)"
            name="variant"
            required
          >
            <USelectMenu
              v-model="variantId"
              :items="variantItems"
              value-key="value"
              :loading="metaLoading"
              placeholder="Выберите вариант"
              icon="i-lucide-file-stack"
              :search-input="{ placeholder: 'Название или номер варианта…', variant: 'none' }"
              class="w-full"
            />
          </UFormField>

          <div
            v-if="variantId != null"
            class="rounded-lg border border-default bg-elevated/40 p-3 text-sm"
          >
            <p class="font-medium text-highlighted">
              {{ variantLabel || 'Выбранный вариант' }}
            </p>
            <p class="text-muted mt-1">
              Дата назначения: {{ assignmentDateLabel }}
            </p>
            <p
              v-if="startTimeLabel"
              class="text-primary mt-1"
            >
              Доступ откроется: {{ startTimeLabel }}
            </p>
            <p
              v-else
              class="text-muted mt-1"
            >
              Вариант будет доступен сразу после назначения.
            </p>
          </div>

          <UFormField label="Кому назначить">
            <div class="flex gap-2">
              <UButton
                label="Группе"
                icon="i-lucide-users-round"
                :color="targetType === 'group' ? 'primary' : 'neutral'"
                :variant="targetType === 'group' ? 'solid' : 'outline'"
                @click="targetType = 'group'"
              />
              <UButton
                label="Ученику"
                icon="i-lucide-user"
                :color="targetType === 'student' ? 'primary' : 'neutral'"
                :variant="targetType === 'student' ? 'solid' : 'outline'"
                @click="targetType = 'student'"
              />
            </div>
          </UFormField>

          <UFormField
            v-if="targetType === 'group'"
            label="Группы"
            name="group"
            required
            help="Можно выбрать несколько групп — вариант будет назначен каждой."
          >
            <USelectMenu
              v-model="groupIds"
              :items="groupItems"
              multiple
              value-key="value"
              :loading="metaLoading"
              placeholder="Выберите группы"
              icon="i-lucide-users-round"
              :search-input="{ placeholder: 'Название или номер группы…', variant: 'none' }"
              class="w-full"
            />
          </UFormField>

          <UFormField
            v-else
            label="Ученики"
            name="student"
            required
            help="Можно выбрать нескольких учеников — вариант будет назначен каждому."
          >
            <USelectMenu
              v-model="studentIds"
              :items="studentItems"
              multiple
              value-key="value"
              :loading="metaLoading"
              placeholder="Выберите учеников"
              icon="i-lucide-user"
              :search-input="{ placeholder: 'Имя или номер ученика…', variant: 'none' }"
              class="w-full"
            />
          </UFormField>
        </template>

        <UFormField label="Режим прохождения">
          <div class="flex flex-wrap gap-2">
            <UButton
              label="Тренажёр"
              icon="i-lucide-dumbbell"
              :color="mode === 'trainer' ? 'primary' : 'neutral'"
              :variant="mode === 'trainer' ? 'solid' : 'outline'"
              @click="mode = 'trainer'"
            />
            <UButton
              label="Проверочная"
              icon="i-lucide-clipboard-check"
              :color="mode === 'exam' ? 'primary' : 'neutral'"
              :variant="mode === 'exam' ? 'solid' : 'outline'"
              @click="mode = 'exam'"
            />
            <UButton
              label="Станция КЕГЭ"
              icon="i-lucide-monitor-check"
              :color="mode === 'simulation' ? 'primary' : 'neutral'"
              :variant="mode === 'simulation' ? 'solid' : 'outline'"
              @click="mode = 'simulation'"
            />
          </div>
          <p class="mt-2 text-xs text-muted">
            {{ mode === 'trainer'
              ? 'Ученик проверяет каждое задание сразу (кнопка «Ответить») и видит результат.'
              : mode === 'simulation'
                ? 'Полноэкранная станция КЕГЭ: регистрация, инструкция, подтверждение данных, код активации и экзамен с таймером.'
                : 'Ученик вводит все ответы и узнаёт баллы после кнопки «Отправить ответы».' }}
          </p>
        </UFormField>

        <USwitch
          v-if="mode === 'simulation'"
          v-model="fullSimulation"
          label="Полная имитация (бланк регистрации)"
          description="Ученик введёт номер бланка; контрольную сумму перенесёт с экрана результата"
        />

        <div class="grid gap-4 sm:grid-cols-3">
          <UFormField label="Доступен с">
            <UInput
              v-model="startTime"
              type="datetime-local"
              icon="i-lucide-calendar-clock"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Мягкий срок">
            <UInput
              v-model="softDeadline"
              type="datetime-local"
              icon="i-lucide-calendar-heart"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Крайний срок">
            <UInput
              v-model="deadline"
              type="datetime-local"
              icon="i-lucide-calendar-x"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField
          v-if="mode !== 'trainer'"
          label="Длительность экзамена, минут"
          help="Если заполнено, таймер считается от начала попытки ученика. Крайний срок остаётся жёсткой границей. Пусто — длительность по предмету (информатика — 235 минут)."
        >
          <UInput
            v-model="durationInput"
            type="number"
            min="1"
            max="10080"
            placeholder="Например, 235"
            icon="i-lucide-timer"
            class="w-full sm:w-56"
          />
        </UFormField>

        <div class="space-y-3 rounded-lg border border-default p-4">
          <USwitch
            v-model="limitAttempts"
            label="Ограничить число попыток"
            description="Если выключено — ученик может проходить вариант неограниченно."
          />
          <UInputNumber
            v-if="limitAttempts"
            v-model="maxAttempts"
            :min="1"
            :max="100"
            class="w-32"
          />
        </div>

        <USwitch
          v-model="showIntro"
          label="Показывать вводный слайд"
          description="Сообщение «Перед началом работы» с соглашениями об обозначениях перед заданиями."
        />

        <USwitch
          v-model="showAnswers"
          label="Показывать правильные ответы"
          description="Ученик увидит верные ответы после сдачи. Авторское решение настраивается отдельно."
        />

        <div class="space-y-3 rounded-lg border border-default p-4">
          <USwitch
            v-model="showSolution"
            label="Показывать авторское решение"
            description="Ученик увидит разбор задания после сдачи, если попытка достигла указанного номера."
          />
          <div
            v-if="showSolution"
            class="flex flex-wrap items-center gap-3"
          >
            <span class="text-sm text-muted">Начиная с попытки</span>
            <UInputNumber
              v-model="solutionFromAttempt"
              :min="1"
              :max="100"
              class="w-28"
            />
          </div>
        </div>

        <USwitch
          v-model="showReview"
          label="Показывать проверку Части 2"
          description="Ученик увидит баллы по критериям и замечания преподавателя после проверки."
        />

        <USwitch
          v-model="allowResubmitPart2"
          label="Разрешить повторную сдачу Части 2"
          description="Ученик сможет изменить развёрнутые ответы после сдачи — проверка вернётся в очередь."
        />
      </div>
    </template>

    <template #footer>
      <div class="flex items-center justify-end gap-2 w-full">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          :label="isEdit ? 'Сохранить' : 'Назначить'"
          :icon="isEdit ? 'i-lucide-check' : 'i-lucide-send'"
          color="primary"
          :loading="loading"
          @click="save"
        />
      </div>
    </template>
  </UModal>
</template>
