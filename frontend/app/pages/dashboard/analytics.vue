<script setup lang="ts">
import type {
  AnalyticsSubmission,
  AnswerStatus,
  AssignmentResponse,
  AttemptDetail,
  CriteriaAnalytics,
  CriteriaReasons,
  StudentCriteriaAnalytics,
  Subject,
  VariantAnalytics
} from '~/types/api'
import type { SubjectColorKey } from '~/utils/subjectColors'

import { SUBJECT_COLOR_KEYS, SUBJECT_COLOR_STYLES } from '~/utils/subjectColors'

definePageMeta({ title: 'Аналитика', roles: ['teacher', 'admin'] })

const assignmentsApi = useAssignmentsApi()
const analyticsApi = useAnalyticsApi()
const attemptsApi = useAttemptsApi()
const subjectsApi = useSubjectsApi()
const route = useRoute()
const toast = useToast()

// Цвета предметов: дефолты (информатика — синий, обществознание — зелёный,
// история — amber) + переопределения пользователя из localStorage.
const { colorKey, colorStyle, setColor, resetAll, hasOverrides } = useSubjectColors()

/** Текущий цвет предмета в редакторе палитры. */
const colorKeyFor = colorKey

/** Класс кружка для сырого ключа цвета (предпросмотр в палитре). */
function colorStyleOverride(key: SubjectColorKey): string {
  return SUBJECT_COLOR_STYLES[key].dot
}

const assignments = ref<AssignmentResponse[]>([])
const subjectCatalog = ref<Subject[]>([])
const variantId = ref<string | undefined>(undefined)
const groupId = ref('0')
const analytics = ref<VariantAnalytics | null>(null)
const loading = ref(false)
const errorMessage = ref('')
const search = ref('')
// Счётчик запросов: ответы устаревших запросов игнорируются (гонка при смене фильтров).
let analyticsRequest = 0

// Назначение, из которого пришли (кнопка «Аналитика» на странице назначений):
// показываем только его учеников, а не весь вариант.
const focusedAssignmentId = ref<number | null>(null)

const focusedAssignment = computed(() =>
  focusedAssignmentId.value != null
    ? assignments.value.find(item => item.id === focusedAssignmentId.value) ?? null
    : null
)

// Варианты, по которым есть назначения: название + предмет (для цвета),
// отсортированы по предмету, затем по названию.
const variantItems = computed(() => {
  const seen = new Map<string, { value: string, label: string, subject: string | null }>()
  for (const assignment of assignments.value) {
    const key = String(assignment.test_template_id)
    if (!seen.has(key)) {
      seen.set(key, {
        value: key,
        label: assignment.variant_title ?? `Вариант #${assignment.test_template_id}`,
        subject: assignment.subject ?? null
      })
    }
  }
  return [...seen.values()].sort(
    (a, b) =>
      subjectName(a.subject ?? '', subjectCatalog.value).localeCompare(
        subjectName(b.subject ?? '', subjectCatalog.value)
      ) || a.label.localeCompare(b.label)
  )
})

/** Цветной кружок предмета варианта (в списке и в триггере селекта). */
function variantDotClass(item: { subject: string | null } | undefined): string {
  return colorStyle(item?.subject ?? null).dot
}

/** Выбранный вариант — для кружка в триггере селекта. */
const selectedVariantItem = computed(() =>
  variantItems.value.find(item => item.value === variantId.value)
)

/** Подпись предмета для списка вариантов. */
function variantSubjectLabel(item: { subject: string | null } | undefined): string {
  return item?.subject ? subjectName(item.subject, subjectCatalog.value) : ''
}

/** Цветные кружки для сгруппированного списка групп не нужны — группы однотипны. */

// Группы, которым назначен выбранный вариант (первый пункт — «все группы»).
const groupItems = computed(() => {
  const seen = new Map<string, string>()
  const vid = variantId.value
  for (const assignment of assignments.value) {
    const at = String(assignment.test_template_id)
    if (vid != null && vid !== '' && at !== vid) {
      continue
    }
    if (assignment.group_id != null) {
      const gkey = String(assignment.group_id)
      if (!seen.has(gkey)) {
        seen.set(gkey, assignment.group_name ?? `Группа #${assignment.group_id}`)
      }
    }
  }
  const groups = [...seen.entries()]
    .map(([value, label]) => ({ value, label }))
    .sort((a, b) => a.label.localeCompare(b.label))
  return [{ value: '0', label: 'Все группы' }, ...groups]
})

// Колонка «Группа» нужна, только когда показано несколько групп сразу.
const showGroupColumn = computed(
  () => focusedAssignmentId.value == null && groupId.value === '0' && groupItems.value.length > 2
)

async function loadAnalytics() {
  if (variantId.value == null || variantId.value === '') {
    analytics.value = null
    return
  }
  const requestId = ++analyticsRequest
  loading.value = true
  errorMessage.value = ''
  try {
    const selectedGroup = groupId.value === '0' ? undefined : Number(groupId.value)
    const result = await analyticsApi.variant(Number(variantId.value), selectedGroup)
    if (requestId === analyticsRequest) {
      analytics.value = result
    }
  } catch (err) {
    // Не перетираем актуальный срез ответом устаревшего запроса.
    if (requestId === analyticsRequest) {
      errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить аналитику')
      analytics.value = null
    }
  } finally {
    if (requestId === analyticsRequest) {
      loading.value = false
    }
  }
}

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    // Справочник нужен для подписей/цветов предметов; его падение не должно
    // ломать экран — ловим отдельно.
    try {
      subjectCatalog.value = await subjectsApi.list()
    } catch {
      subjectCatalog.value = []
    }
    assignments.value = await assignmentsApi.list()

    // Фокус на конкретном назначении (переход со страницы «Назначения»).
    const queryAssignment = Number(route.query.assignment)
    if (Number.isFinite(queryAssignment) && queryAssignment > 0) {
      const target = assignments.value.find(item => item.id === queryAssignment)
      if (target) {
        focusedAssignmentId.value = target.id
        variantId.value = String(target.test_template_id)
        groupId.value = target.group_id != null ? String(target.group_id) : '0'
      }
    }

    if (variantId.value == null || variantId.value === '') {
      const queryVariant = Number(route.query.variant)
      variantId.value = Number.isFinite(queryVariant) && queryVariant > 0
        ? String(queryVariant)
        : variantItems.value[0]?.value
    }
    if (groupId.value === '0') {
      const queryGroup = Number(route.query.group)
      if (Number.isFinite(queryGroup) && queryGroup > 0) {
        groupId.value = String(queryGroup)
      }
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить назначения')
    loading.value = false
    return
  }
  // Аналитика подтянется по watch на variantId/groupId (refs только что изменились).
}

onMounted(load)

// Один watch на оба параметра: смена варианта и группы не порождает два запроса.
watch([variantId, groupId], () => {
  // Сбрасываем группу, если она не относится к выбранному варианту.
  if (!groupItems.value.some(item => item.value === groupId.value)) {
    groupId.value = '0'
    return
  }
  // Новый срез — старый поиск может скрыть всех учеников, сбрасываем его.
  search.value = ''
  loadAnalytics()
})

// Срез по выбранному варианту/группе; при фокусе на назначении — только его ученики.
const scopedSubmissions = computed(() => {
  const list = analytics.value?.submissions ?? []
  if (focusedAssignmentId.value == null) {
    return list
  }
  return list.filter(item => item.assignment_id === focusedAssignmentId.value)
})

// Считаем уникальных учеников: в срез может попасть один ученик из нескольких групп.
const assignedCount = computed(
  () => new Set(scopedSubmissions.value.map(item => item.student_id)).size
)

const finishedSubmissions = computed(
  () => scopedSubmissions.value.filter(item => item.is_finished)
)

const averageScore = computed(() => {
  const scored = finishedSubmissions.value
    .map(item => item.score)
    .filter((value): value is number => value != null)
  if (!scored.length) {
    return null
  }
  return scored.reduce((sum, value) => sum + value, 0) / scored.length
})

/** Средний балл с русским разделителем дробной части (4,5). */
const averageScoreLabel = computed(() =>
  averageScore.value == null
    ? '—'
    : averageScore.value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
)

const displayedSubmissions = computed(() => {
  let list = [...scopedSubmissions.value]
  const term = search.value.trim().toLowerCase()
  if (term) {
    list = list.filter(item => item.username.toLowerCase().includes(term))
  }
  return list
})

function statusColor(status: AnswerStatus | undefined): string {
  if (status === 'correct') {
    return 'bg-success'
  }
  if (status === 'partial') {
    return 'bg-warning'
  }
  if (status === 'incorrect') {
    return 'bg-error'
  }
  return 'bg-elevated border border-default'
}

function statusTitle(order: number, submission: AnalyticsSubmission): string {
  const status = submission.statuses[String(order)]
  const label = status === 'correct'
    ? 'Верно'
    : status === 'partial'
      ? 'Частично верно'
      : status === 'incorrect'
        ? 'Неверно'
        : 'Нет ответа'
  return `Задание ${order}: ${label}`
}

const reviewOpen = ref(false)
const reviewLoading = ref(false)
const review = ref<AttemptDetail | null>(null)
const reviewStudent = ref<string | null>(null)

// Карточка успеваемости ученика (ТЗ, раздел 12).
const studentCardOpen = ref(false)
const studentCardId = ref<string | null>(null)
const studentCardName = ref<string | null>(null)

function openStudentCard(submission: AnalyticsSubmission) {
  studentCardId.value = submission.student_id
  studentCardName.value = submission.username
  studentCardOpen.value = true
}

async function openReview(submission: AnalyticsSubmission) {
  if (!submission.attempt_id) {
    return
  }
  reviewStudent.value = submission.username
  review.value = null
  reviewOpen.value = true
  reviewLoading.value = true
  try {
    review.value = await attemptsApi.detail(submission.attempt_id)
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить попытку',
      description: apiErrorMessage(err),
      color: 'error'
    })
    reviewOpen.value = false
  } finally {
    reviewLoading.value = false
  }
}

// --- Аналитика по критериям Части 2 (ТЗ, раздел 12) ---
const criteria = ref<CriteriaAnalytics | null>(null)
const criteriaReasons = ref<CriteriaReasons | null>(null)
const criteriaLoading = ref(false)
// Счётчик запросов: ответы устаревших срезов игнорируются.
let criteriaRequest = 0

const criteriaStats = computed(() => criteria.value?.criteria ?? [])
const criteriaReasonsList = computed(() => criteriaReasons.value?.reasons ?? [])
// Критерии считаются по предмету варианта; показываем блок, только если есть проверенные работы.
const hasCriteriaData = computed(
  () => (criteria.value?.reviews_count ?? 0) > 0 || criteriaReasonsList.value.length > 0
)

async function loadCriteria() {
  const source = analytics.value
  if (!source) {
    criteria.value = null
    criteriaReasons.value = null
    return
  }
  const current = ++criteriaRequest
  criteriaLoading.value = true
  try {
    const scope = {
      testTemplateId: source.test_template_id,
      groupId: groupId.value === '0' ? undefined : Number(groupId.value)
    }
    const [stats, reasons] = await Promise.all([
      analyticsApi.criteria(source.subject, scope),
      analyticsApi.criteriaReasons(source.subject, scope)
    ])
    if (current === criteriaRequest) {
      criteria.value = stats
      criteriaReasons.value = reasons
    }
  } catch {
    if (current === criteriaRequest) {
      criteria.value = null
      criteriaReasons.value = null
    }
  } finally {
    if (current === criteriaRequest) {
      criteriaLoading.value = false
    }
  }
}

// Новый срез аналитики — перечитываем критерии по тому же фильтру.
watch(analytics, loadCriteria)

const studentCriteriaOpen = ref(false)
const studentCriteriaLoading = ref(false)
const studentCriteriaStudent = ref('')
const studentCriteria = ref<StudentCriteriaAnalytics | null>(null)

async function openStudentCriteria(submission: AnalyticsSubmission) {
  studentCriteriaStudent.value = submission.username
  studentCriteria.value = null
  studentCriteriaOpen.value = true
  studentCriteriaLoading.value = true
  try {
    studentCriteria.value = await analyticsApi.studentCriteria(
      submission.student_id,
      analytics.value?.subject
    )
  } catch (err) {
    toast.add({
      title: 'Не удалось загрузить динамику по критериям',
      description: apiErrorMessage(err),
      color: 'error'
    })
    studentCriteriaOpen.value = false
  } finally {
    studentCriteriaLoading.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Аналитика
        </h1>
        <p class="text-sm text-muted">
          Последняя попытка каждого ученика по варианту, сгруппировано по группам.
        </p>
      </div>

      <div class="flex flex-col gap-3 sm:flex-row sm:items-end">
        <UFormField
          label="Вариант"
          class="w-full sm:w-72"
        >
          <USelectMenu
            v-model="variantId"
            :items="variantItems"
            value-key="value"
            placeholder="Поиск варианта…"
            icon="i-lucide-file-text"
            :search-input="{ placeholder: 'Введите название или предмет…', variant: 'none' }"
            :disabled="!variantItems.length"
            class="w-full"
            @update:model-value="focusedAssignmentId = null"
          >
            <template #leading>
              <span
                class="size-2 rounded-full shrink-0"
                :class="variantDotClass(selectedVariantItem)"
              />
            </template>
            <template #item-leading="{ item }">
              <span
                class="size-2 rounded-full shrink-0"
                :class="variantDotClass(item)"
              />
            </template>
            <template #item-label="{ item }">
              <span class="flex min-w-0 items-baseline gap-1.5">
                <span class="truncate">{{ item.label }}</span>
                <span
                  v-if="variantSubjectLabel(item)"
                  class="text-xs text-muted truncate"
                >
                  {{ variantSubjectLabel(item) }}
                </span>
              </span>
            </template>
          </USelectMenu>
        </UFormField>

        <UFormField
          label="Группа"
          class="w-full sm:w-60"
        >
          <USelectMenu
            v-model="groupId"
            :items="groupItems"
            value-key="value"
            placeholder="Поиск группы…"
            icon="i-lucide-users"
            :search-input="{ placeholder: 'Название группы…', variant: 'none' }"
            :disabled="!groupItems.length || groupItems.length <= 1"
            class="w-full"
            @update:model-value="focusedAssignmentId = null"
          />
        </UFormField>

        <UPopover>
          <UButton
            label="Цвета"
            icon="i-lucide-palette"
            color="neutral"
            variant="soft"
            :trailing-icon="hasOverrides ? 'i-lucide-circle-dot' : undefined"
          />
          <template #content>
            <div class="w-80 p-3">
              <div class="mb-2 flex items-center justify-between">
                <p class="text-sm font-medium text-highlighted">
                  Цвета предметов
                </p>
                <UButton
                  v-if="hasOverrides"
                  label="Сбросить"
                  icon="i-lucide-rotate-ccw"
                  color="neutral"
                  variant="ghost"
                  size="xs"
                  @click="resetAll"
                />
              </div>
              <p class="mb-3 text-xs text-muted">
                Цвет подсвечивает варианты предмета в списке и заголовке.
              </p>
              <div
                v-if="!subjectCatalog.length"
                class="text-sm text-muted"
              >
                Справочник предметов пуст.
              </div>
              <ul
                v-else
                class="space-y-2"
              >
                <li
                  v-for="subject in subjectCatalog"
                  :key="subject.code"
                  class="flex items-center justify-between gap-2"
                >
                  <span class="flex min-w-0 items-center gap-2 text-sm text-toned">
                    <span
                      class="size-2.5 rounded-full shrink-0"
                      :class="colorStyle(subject.code).dot"
                    />
                    <span class="truncate">{{ subject.name }}</span>
                  </span>
                  <span class="flex gap-1">
                    <button
                      v-for="key in SUBJECT_COLOR_KEYS"
                      :key="key"
                      type="button"
                      class="size-5 rounded-full transition-transform hover:scale-110"
                      :class="[
                        colorKeyFor(subject.code) === key
                          ? 'ring-2 ring-highlighted ring-offset-1 ring-offset-default'
                          : '',
                        colorStyleOverride(key)
                      ]"
                      :title="key"
                      @click="setColor(subject.code, key)"
                    />
                  </span>
                </li>
              </ul>
            </div>
          </template>
        </UPopover>
      </div>
    </div>

    <div
      v-if="focusedAssignment"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary/30 bg-primary/5 px-3 py-2"
    >
      <div class="flex items-center gap-2 text-sm">
        <UIcon
          name="i-lucide-filter"
          class="size-4 shrink-0 text-primary"
        />
        <span class="text-highlighted">
          {{ focusedAssignment.variant_title ?? `Вариант #${focusedAssignment.test_template_id}` }}
          <span class="text-muted">
            · {{ focusedAssignment.group_id != null
              ? `Группа: ${focusedAssignment.group_name ?? focusedAssignment.group_id}`
              : `Ученик: ${focusedAssignment.student_username ?? focusedAssignment.student_id}` }}
          </span>
        </span>
      </div>
      <UButton
        label="Показать все"
        icon="i-lucide-x"
        color="neutral"
        variant="ghost"
        size="xs"
        @click="focusedAssignmentId = null"
      />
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

    <template v-else-if="!errorMessage && !assignments.length">
      <div class="rounded-xl border border-dashed border-default p-10 text-center">
        <UIcon
          name="i-lucide-calendar-clock"
          class="size-10 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          Назначений пока нет
        </p>
        <p class="text-sm text-muted mt-1">
          Назначьте вариант, чтобы отслеживать результаты учеников.
        </p>
        <UButton
          class="mt-4"
          label="К назначениям"
          icon="i-lucide-calendar-plus"
          color="primary"
          to="/dashboard/assignments"
        />
      </div>
    </template>

    <template v-else-if="!errorMessage && analytics">
      <div class="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ assignedCount }}
          </p>
          <p class="text-sm text-muted">
            Всего учеников
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-success">
            {{ finishedSubmissions.length }}
          </p>
          <p class="text-sm text-muted">
            Сдано работ
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ averageScoreLabel }}
          </p>
          <p class="text-sm text-muted">
            Средний балл
          </p>
        </UCard>
        <UCard>
          <p class="text-3xl font-semibold text-highlighted">
            {{ analytics.max_score }}
          </p>
          <p class="text-sm text-muted">
            Максимум баллов
          </p>
        </UCard>
      </div>

      <UCard>
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="flex flex-wrap items-center gap-2">
              <UBadge
                v-if="analytics.subject"
                :label="subjectName(analytics.subject, subjectCatalog)"
                :class="colorStyle(analytics.subject).badge"
                icon="i-lucide-book-open"
              />
              <UBadge
                v-if="analytics.mode"
                :label="analytics.mode === 'trainer' ? 'Тренажёр' : 'Проверочная'"
                :icon="analytics.mode === 'trainer' ? 'i-lucide-dumbbell' : 'i-lucide-clipboard-check'"
                :color="analytics.mode === 'trainer' ? 'primary' : 'neutral'"
                variant="subtle"
              />
              <span class="text-sm text-muted">
                {{ analytics.variant_title ?? `Вариант #${analytics.test_template_id}` }}
              </span>
            </div>
            <div class="flex flex-wrap items-center gap-3">
              <UInput
                v-model="search"
                placeholder="Поиск по ученику"
                icon="i-lucide-search"
                aria-label="Поиск по ученику"
                size="sm"
                class="w-full sm:w-52"
              />
              <div class="flex flex-wrap items-center gap-3 text-xs text-muted">
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-success" /> верно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-warning" /> частично
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-error" /> неверно
                </span>
                <span class="inline-flex items-center gap-1.5">
                  <span class="size-3 rounded-xs bg-elevated border border-default" /> нет ответа
                </span>
              </div>
            </div>
          </div>
        </template>

        <div
          v-if="!scopedSubmissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-users"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Никого нет
          </p>
          <p class="text-sm text-muted mt-1">
            Вариант ещё никому не назначен в этом срезе.
          </p>
        </div>
        <div
          v-else-if="!displayedSubmissions.length"
          class="py-10 text-center"
        >
          <UIcon
            name="i-lucide-user-search"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="font-medium text-highlighted">
            Ничего не найдено
          </p>
          <p class="text-sm text-muted mt-1">
            Измените поисковый запрос.
          </p>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th class="sticky left-0 z-10 bg-default px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Ученик
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Балл
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Тест
                </th>
                <th
                  v-for="task in analytics.tasks"
                  :key="task.order"
                  class="px-1 py-2 text-center text-xs font-medium text-muted"
                  :title="`Задание ${task.order} (№${task.number})`"
                >
                  {{ task.order }}
                </th>
                <th class="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              <template
                v-for="(submission, index) in displayedSubmissions"
                :key="`${submission.assignment_id}-${submission.student_id}`"
              >
                <tr
                  v-if="showGroupColumn && (index === 0 || displayedSubmissions[index - 1]?.group_name !== submission.group_name)"
                  class="bg-elevated"
                >
                  <td
                    :colspan="analytics.tasks.length + 4"
                    class="px-3 py-1.5 text-xs font-semibold uppercase tracking-wide text-muted"
                  >
                    {{ submission.group_name ?? 'Без группы' }}
                  </td>
                </tr>
                <tr>
                  <td class="sticky left-0 z-10 bg-default px-3 py-2 whitespace-nowrap">
                    <p class="font-medium text-highlighted">
                      {{ submission.username }}
                    </p>
                    <p class="text-xs text-muted">
                      <template v-if="submission.is_finished">
                        Сдано · попыток: {{ submission.attempts_count }}
                      </template>
                      <template v-else-if="submission.has_attempt">
                        В процессе · попыток: {{ submission.attempts_count }}
                      </template>
                      <template v-else>
                        Не приступал
                      </template>
                    </p>
                  </td>
                  <td class="px-3 py-2 whitespace-nowrap font-mono text-toned">
                    <template v-if="submission.score != null">
                      {{ submission.score }}/{{ analytics.max_score }}
                    </template>
                    <template v-else>
                      —
                    </template>
                  </td>
                  <td class="px-3 py-2 whitespace-nowrap font-mono text-toned">
                    <template v-if="submission.test_score != null">
                      {{ submission.test_score }}
                    </template>
                    <template v-else>
                      —
                    </template>
                  </td>
                  <td
                    v-for="task in analytics.tasks"
                    :key="task.order"
                    class="px-1 py-2"
                  >
                    <span
                      class="block h-5 w-5 rounded-xs"
                      role="img"
                      :class="statusColor(submission.statuses[String(task.order)])"
                      :title="statusTitle(task.order, submission)"
                      :aria-label="statusTitle(task.order, submission)"
                    />
                  </td>
                  <td class="px-3 py-2 text-right">
                    <div class="flex items-center justify-end gap-1">
                      <UButton
                        v-if="hasCriteriaData"
                        label="Критерии"
                        icon="i-lucide-list-checks"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        @click="openStudentCriteria(submission)"
                      />
                      <UButton
                        icon="i-lucide-chart-line"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        aria-label="Успеваемость ученика"
                        title="Успеваемость ученика"
                        @click="openStudentCard(submission)"
                      />
                      <UButton
                        label="Разбор"
                        icon="i-lucide-search"
                        color="neutral"
                        variant="ghost"
                        size="xs"
                        :disabled="!submission.has_attempt"
                        @click="openReview(submission)"
                      />
                    </div>
                  </td>
                </tr>
              </template>
            </tbody>
          </table>
        </div>
      </UCard>

      <UCard v-if="criteriaLoading || hasCriteriaData">
        <template #header>
          <div class="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 class="font-semibold text-highlighted">
                Критерии Части 2
              </h2>
              <p class="text-sm text-muted">
                Где чаще всего теряются баллы по проверенным развёрнутым ответам.
              </p>
            </div>
            <UBadge
              v-if="criteria"
              :label="`Проверок: ${criteria.reviews_count}`"
              color="neutral"
              variant="subtle"
              icon="i-lucide-clipboard-check"
            />
          </div>
        </template>

        <div
          v-if="criteriaLoading"
          class="flex items-center justify-center py-8"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <div
          v-else
          class="grid gap-6 lg:grid-cols-2"
        >
          <div>
            <h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
              Статистика по критериям
            </h3>
            <div
              v-if="criteriaStats.length"
              class="overflow-x-auto"
            >
              <table class="w-full text-sm">
                <thead>
                  <tr class="text-muted">
                    <th class="px-2 py-2 text-left font-medium">
                      Задание
                    </th>
                    <th class="px-2 py-2 text-left font-medium">
                      Критерий
                    </th>
                    <th class="px-2 py-2 text-right font-medium">
                      Баллы
                    </th>
                    <th class="px-2 py-2 text-right font-medium">
                      Доля потерь
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="stat in criteriaStats"
                    :key="`${stat.task_number}-${stat.criterion_code}`"
                    class="border-t border-default"
                  >
                    <td class="px-2 py-2 whitespace-nowrap text-muted">
                      №{{ stat.task_number }}
                    </td>
                    <td class="px-2 py-2 text-toned">
                      {{ stat.criterion_title ?? stat.criterion_code ?? '—' }}
                      <span class="block text-xs text-muted">проверок: {{ stat.reviews_count }}</span>
                    </td>
                    <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                      {{ stat.points }}/{{ stat.max_points }}
                    </td>
                    <td class="px-2 py-2 text-right whitespace-nowrap">
                      <UBadge
                        :label="`${stat.loss_share_percent}%`"
                        :color="stat.loss_share_percent >= 25 ? 'error' : stat.loss_share_percent >= 10 ? 'warning' : 'neutral'"
                        variant="subtle"
                      />
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p
              v-else
              class="text-sm text-muted"
            >
              Проверенных работ по критериям пока нет.
            </p>
          </div>

          <div>
            <h3 class="mb-3 text-xs font-semibold uppercase tracking-wide text-muted">
              Типовые причины снятия баллов
            </h3>
            <ul
              v-if="criteriaReasonsList.length"
              class="space-y-2"
            >
              <li
                v-for="reason in criteriaReasonsList"
                :key="reason.reason"
                class="flex items-start justify-between gap-3 rounded-lg border border-default px-3 py-2"
              >
                <div class="min-w-0">
                  <p class="text-sm text-toned">
                    {{ reason.reason }}
                  </p>
                  <p class="text-xs text-muted">
                    замечаний: {{ reason.count }} · снято: {{ Math.abs(reason.points_delta) }} б.
                  </p>
                </div>
                <UBadge
                  :label="`${reason.share_percent}%`"
                  color="warning"
                  variant="subtle"
                />
              </li>
            </ul>
            <p
              v-else
              class="text-sm text-muted"
            >
              Типовых причин пока нет.
            </p>
          </div>
        </div>
      </UCard>
    </template>

    <UModal
      v-model:open="reviewOpen"
      :title="reviewStudent ? `Попытка: ${reviewStudent}` : 'Разбор попытки'"
      :ui="{ content: 'max-w-3xl' }"
    >
      <template #body>
        <div
          v-if="reviewLoading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <AttemptReview
          v-else-if="review"
          :detail="review"
        />
      </template>
    </UModal>

    <UModal
      v-model:open="studentCriteriaOpen"
      :title="`Динамика по критериям: ${studentCriteriaStudent}`"
      :ui="{ content: 'max-w-2xl' }"
    >
      <template #body>
        <div
          v-if="studentCriteriaLoading"
          class="flex items-center justify-center py-10"
        >
          <UIcon
            name="i-lucide-loader-circle"
            class="size-6 animate-spin text-muted"
          />
        </div>
        <div
          v-else-if="!studentCriteria?.points.length"
          class="py-8 text-center"
        >
          <UIcon
            name="i-lucide-clipboard-x"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="text-sm text-muted">
            У ученика пока нет проверенных развёрнутых ответов по критериям.
          </p>
        </div>
        <div
          v-else
          class="space-y-4"
        >
          <div
            v-for="entry in studentCriteria.points"
            :key="entry.attempt_id"
            class="rounded-lg border border-default p-3"
          >
            <div class="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span class="text-sm font-medium text-highlighted">
                {{ entry.variant_title ?? `Вариант #${entry.test_template_id}` }}
              </span>
              <span class="text-xs text-muted">
                {{ formatDateTime(entry.finished_at) }}
                <template v-if="entry.score != null"> · {{ entry.score }} б.</template>
                <template v-if="entry.test_score != null"> · тест: {{ entry.test_score }}</template>
              </span>
            </div>
            <div class="space-y-1">
              <div
                v-for="(point, pointIndex) in entry.criteria"
                :key="pointIndex"
                class="flex items-center justify-between gap-3 text-sm"
              >
                <span class="min-w-0 truncate text-toned">
                  {{ point.criterion_title ?? point.criterion_code ?? 'Критерий' }}
                </span>
                <UBadge
                  :label="`${point.points}/${point.max_points}`"
                  :color="point.points >= point.max_points ? 'success' : point.points > 0 ? 'warning' : 'error'"
                  variant="subtle"
                />
              </div>
            </div>
          </div>
        </div>
      </template>
    </UModal>

    <StudentAnalyticsModal
      v-model:open="studentCardOpen"
      :student-id="studentCardId"
      :username="studentCardName"
    />
  </div>
</template>
