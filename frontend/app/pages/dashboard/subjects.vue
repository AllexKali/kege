<script setup lang="ts">
import type { Subject, SubjectCreate, SubjectProfile, SubjectTaskSpecInput } from '~/types/api'

definePageMeta({ title: 'Предметы', roles: ['admin'] })

const subjectsApi = useSubjectsApi()
const toast = useToast()

const subjects = ref<Subject[]>([])
const selected = ref('')
const profile = ref<SubjectProfile | null>(null)
const loading = ref(false)
const profileLoading = ref(false)
const errorMessage = ref('')

/** Редактируемые максимумы баллов по номерам заданий. */
const maxEdits = ref<Record<number, number | undefined>>({})
const savingTask = ref<number | null>(null)
const resettingTask = ref<number | null>(null)

const createOpen = ref(false)
const creating = ref(false)
const createError = ref('')
const createForm = reactive({
  code: '',
  name: '',
  mode: 'copy' as 'copy' | 'manual',
  copyFrom: '',
  taskCount: 10,
  part1Count: 5,
  manualReview: false
})

const subjectItems = computed(() => subjects.value.map(item => ({ label: item.name, value: item.code })))
const copyFromItems = computed(() => subjects.value.map(item => ({
  label: `${item.name} · ${item.code}`,
  value: item.code
})))

function syncMaxEdits() {
  const values: Record<number, number | undefined> = {}
  for (const task of profile.value?.tasks ?? []) {
    values[task.exam_number] = task.max_score ?? undefined
  }
  maxEdits.value = values
}

async function loadSubjects() {
  loading.value = true
  errorMessage.value = ''
  try {
    subjects.value = await subjectsApi.list()
    if (!selected.value && subjects.value.length) {
      selected.value = subjects.value[0]!.code
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы')
  } finally {
    loading.value = false
  }
}

async function loadProfile() {
  if (!selected.value) {
    profile.value = null
    return
  }
  profileLoading.value = true
  errorMessage.value = ''
  try {
    profile.value = await subjectsApi.profile(selected.value)
    syncMaxEdits()
  } catch (err) {
    profile.value = null
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить профиль предмета')
  } finally {
    profileLoading.value = false
  }
}

watch(selected, () => {
  loadProfile()
})

onMounted(async () => {
  await loadSubjects()
  await loadProfile()
})

async function saveTaskMax(examNumber: number) {
  if (!profile.value) {
    return
  }
  const raw = maxEdits.value[examNumber]
  const value = Number(raw)
  if (!Number.isFinite(value) || value <= 0) {
    toast.add({ title: 'Максимум должен быть положительным числом', color: 'error' })
    return
  }
  savingTask.value = examNumber
  try {
    profile.value = await subjectsApi.setTaskMax(profile.value.code, examNumber, value)
    syncMaxEdits()
    toast.add({ title: `Максимум задания №${examNumber} сохранён`, color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось сохранить максимум',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    savingTask.value = null
  }
}

async function resetTaskMax(examNumber: number) {
  if (!profile.value) {
    return
  }
  resettingTask.value = examNumber
  try {
    profile.value = await subjectsApi.resetTaskMax(profile.value.code, examNumber)
    syncMaxEdits()
    toast.add({ title: `Максимум задания №${examNumber} сброшен`, color: 'success' })
  } catch (err) {
    toast.add({
      title: 'Не удалось сбросить максимум',
      description: apiErrorMessage(err),
      color: 'error'
    })
  } finally {
    resettingTask.value = null
  }
}

function openCreate() {
  createError.value = ''
  createForm.code = ''
  createForm.name = ''
  createForm.mode = 'copy'
  createForm.copyFrom = subjects.value[0]?.code ?? ''
  createForm.taskCount = 10
  createForm.part1Count = 5
  createForm.manualReview = false
  createOpen.value = true
}

/** Структура для нового предмета при ручном создании (без шаблона). */
function manualTasks(): SubjectTaskSpecInput[] {
  const total = Math.max(0, Math.min(100, Number(createForm.taskCount) || 0))
  const part1 = Math.max(0, Math.min(total, Number(createForm.part1Count) || 0))
  return Array.from({ length: total }, (_, index) => {
    const number = index + 1
    const part = number <= part1 ? 1 : 2
    return {
      exam_number: number,
      part,
      max_score: 1,
      answer_types: part === 2 ? ['extended'] : ['text'],
      group: null
    }
  })
}

async function createSubject() {
  createError.value = ''
  if (!/^[a-z][a-z0-9_]{1,49}$/.test(createForm.code)) {
    createError.value = 'Код: латиница в нижнем регистре, цифры и подчёркивания (2–50 символов)'
    return
  }
  if (!createForm.name.trim()) {
    createError.value = 'Укажите название предмета'
    return
  }

  const body: SubjectCreate = {
    code: createForm.code,
    name: createForm.name.trim(),
    manual_review: createForm.manualReview
  }
  if (createForm.mode === 'copy') {
    if (!createForm.copyFrom) {
      createError.value = 'Выберите предмет-шаблон'
      return
    }
    body.copy_from = createForm.copyFrom
  } else {
    const tasks = manualTasks()
    if (!tasks.length) {
      createError.value = 'Укажите количество заданий'
      return
    }
    body.tasks = tasks
  }

  creating.value = true
  try {
    const created = await subjectsApi.create(body)
    createOpen.value = false
    await loadSubjects()
    selected.value = created.code
    profile.value = created
    syncMaxEdits()
    toast.add({ title: `Предмет «${created.name}» создан`, color: 'success' })
  } catch (err) {
    createError.value = apiErrorMessage(err, 'Не удалось создать предмет')
  } finally {
    creating.value = false
  }
}
</script>

<template>
  <div class="space-y-6">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h1 class="text-xl font-semibold text-highlighted">
          Предметы и баллы
        </h1>
        <p class="text-sm text-muted">
          Создание предметов и максимумы баллов за номера заданий.
        </p>
      </div>
      <UButton
        label="Новый предмет"
        icon="i-lucide-plus"
        color="primary"
        @click="openCreate"
      />
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
    />

    <UCard>
      <div class="flex flex-wrap items-end gap-4">
        <UFormField
          label="Предмет"
          class="min-w-64 flex-1"
        >
          <USelectMenu
            v-model="selected"
            :items="subjectItems"
            value-key="value"
            :loading="loading"
            placeholder="Выберите предмет"
            class="w-full"
          />
        </UFormField>
        <div
          v-if="profile"
          class="text-sm text-muted"
        >
          Максимум за вариант:
          <span class="font-semibold text-highlighted">{{ profile.max_primary_score }}</span>
        </div>
      </div>
    </UCard>

    <UCard v-if="profile">
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="font-semibold text-highlighted">
              {{ profile.name }}
            </h2>
            <p class="text-sm text-muted">
              Код: <span class="font-mono">{{ profile.code }}</span> ·
              заданий: {{ profile.tasks.length }} ·
              ручная проверка: {{ profile.manual_review ? 'да' : 'нет' }}
            </p>
          </div>
          <UBadge
            :label="`${profile.part1_max} + ${profile.part2_max}`"
            color="neutral"
            variant="subtle"
          />
        </div>
      </template>

      <div
        v-if="profileLoading"
        class="flex justify-center py-8"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-6 animate-spin text-muted"
        />
      </div>

      <div
        v-else
        class="space-y-2"
      >
        <p class="text-xs text-muted">
          Максимум применяется к новым заданиям и импорту, а также к уже существующим
          заданиям этого номера. Пустое значение — использовать значение профиля.
        </p>

        <div
          v-for="task in profile.tasks"
          :key="task.exam_number"
          class="flex flex-wrap items-center gap-3 rounded-lg border border-default px-3 py-2"
        >
          <span class="w-16 font-semibold text-highlighted">№{{ task.exam_number }}</span>
          <UBadge
            :label="`Часть ${task.part}`"
            color="neutral"
            variant="subtle"
            size="sm"
          />
          <span class="text-xs text-muted">
            {{ task.answer_types.join(', ') }}
          </span>
          <UBadge
            v-if="task.group"
            :label="task.group"
            color="primary"
            variant="subtle"
            size="sm"
          />
          <div class="ml-auto flex items-center gap-2">
            <UInputNumber
              v-model="maxEdits[task.exam_number]"
              :min="0.5"
              :step="0.5"
              :max="100"
              class="w-28"
            />
            <span class="text-xs text-muted">балл(ов)</span>
            <UButton
              label="Сохранить"
              size="sm"
              icon="i-lucide-check"
              :loading="savingTask === task.exam_number"
              :disabled="savingTask !== null || resettingTask !== null"
              @click="saveTaskMax(task.exam_number)"
            />
            <UButton
              label="Сбросить"
              size="sm"
              color="neutral"
              variant="ghost"
              icon="i-lucide-rotate-ccw"
              :loading="resettingTask === task.exam_number"
              :disabled="savingTask !== null || resettingTask !== null"
              @click="resetTaskMax(task.exam_number)"
            />
          </div>
        </div>
      </div>
    </UCard>

    <UModal
      v-model:open="createOpen"
      title="Новый предмет"
      description="Создайте структуру экзамена: скопируйте шаблон или задайте число заданий."
      :ui="{ content: 'sm:max-w-lg' }"
    >
      <template #body>
        <div class="space-y-4">
          <UAlert
            v-if="createError"
            color="error"
            variant="subtle"
            icon="i-lucide-triangle-alert"
            :description="createError"
          />

          <div class="grid gap-4 sm:grid-cols-2">
            <UFormField
              label="Код"
              required
            >
              <UInput
                v-model="createForm.code"
                placeholder="e.g. physics"
                class="w-full"
              />
            </UFormField>
            <UFormField
              label="Название"
              required
            >
              <UInput
                v-model="createForm.name"
                placeholder="Физика"
                class="w-full"
              />
            </UFormField>
          </div>

          <UFormField label="Структура">
            <div class="flex flex-wrap gap-2">
              <UButton
                label="Скопировать шаблон"
                icon="i-lucide-copy"
                :color="createForm.mode === 'copy' ? 'primary' : 'neutral'"
                :variant="createForm.mode === 'copy' ? 'solid' : 'outline'"
                @click="createForm.mode = 'copy'"
              />
              <UButton
                label="С нуля"
                icon="i-lucide-list-plus"
                :color="createForm.mode === 'manual' ? 'primary' : 'neutral'"
                :variant="createForm.mode === 'manual' ? 'solid' : 'outline'"
                @click="createForm.mode = 'manual'"
              />
            </div>
          </UFormField>

          <UFormField
            v-if="createForm.mode === 'copy'"
            label="Предмет-шаблон"
            required
          >
            <USelectMenu
              v-model="createForm.copyFrom"
              :items="copyFromItems"
              value-key="value"
              placeholder="Выберите предмет"
              class="w-full"
            />
          </UFormField>

          <div
            v-else
            class="grid gap-4 sm:grid-cols-2"
          >
            <UFormField label="Всего заданий">
              <UInputNumber
                v-model="createForm.taskCount"
                :min="1"
                :max="100"
                class="w-full"
              />
            </UFormField>
            <UFormField label="Из них часть 1">
              <UInputNumber
                v-model="createForm.part1Count"
                :min="0"
                :max="100"
                class="w-full"
              />
            </UFormField>
            <p class="text-xs text-muted sm:col-span-2">
              Задания части 1 получат тип ответа «text», части 2 — «extended».
              Максимумы баллов можно изменить после создания.
            </p>
          </div>

          <USwitch
            v-model="createForm.manualReview"
            label="Есть задания с ручной проверкой"
            description="Часть 2 проверяет преподаватель по критериям."
          />
        </div>
      </template>

      <template #footer>
        <div class="flex w-full items-center justify-end gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="createOpen = false"
          />
          <UButton
            label="Создать"
            icon="i-lucide-plus"
            color="primary"
            :loading="creating"
            @click="createSubject"
          />
        </div>
      </template>
    </UModal>
  </div>
</template>
