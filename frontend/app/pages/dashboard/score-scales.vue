<script setup lang="ts">
import type { Subject } from '~/types/api'

definePageMeta({ title: 'Шкала перевода', roles: ['teacher', 'admin'] })

const api = useScoreScalesApi()
const subjectsApi = useSubjectsApi()
const toast = useToast()

const subjects = ref<Subject[]>([])
const subject = ref<string>('')
const year = ref<number>(new Date().getFullYear())

/** Редактируемая строка шкалы (числа приходят из UInput как строки — читаем через Number). */
interface EditableScaleRow {
  primary_score: number | null
  test_score: number | null
}

const rows = ref<EditableScaleRow[]>([])
/** Максимум первичного балла для выбранной шкалы (можно изменить и сохранить). */
const maxPrimary = ref<number | string | undefined>(undefined)
/** Максимум из профиля предмета — значение по умолчанию. */
const defaultMaxPrimary = ref<number | null>(null)
/** Есть ли сохранённые строки шкалы для выбранной пары (предмет, год). */
const hasScale = ref(false)
const loading = ref(false)
const saving = ref(false)
const errorMessage = ref('')
const bulkText = ref('')

const convertPrimary = ref<number | null>(null)
const convertResult = ref<number | null>(null)
const convertFound = ref(false)
const converting = ref(false)

const subjectItems = computed(() => subjects.value.map(item => ({ label: item.name, value: item.code })))

const yearValid = computed(() => {
  const value = Number(year.value)
  return Number.isInteger(value) && value >= 2000 && value <= 2100
})

/** Пустое поле означает «взять максимум из профиля предмета». */
function normalizedMaxPrimary(): number | null {
  const raw = maxPrimary.value
  if (raw == null || raw === '') {
    return null
  }
  const value = Number(raw)
  return Number.isFinite(value) ? value : null
}

/** Верхняя граница для полей первичного балла в таблице. */
const rowMaxPrimary = computed(() => normalizedMaxPrimary() ?? 1000)

const canSave = computed(() => subject.value !== '' && yearValid.value && !saving.value && !loading.value)

async function loadSubjects() {
  try {
    subjects.value = await subjectsApi.list()
    if (!subject.value && subjects.value.length) {
      subject.value = subjects.value[0]!.code
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить предметы')
  }
}

async function loadScale() {
  if (!subject.value) {
    return
  }
  // Пустое/некорректное поле года (UInput отдаёт строку) — не дёргаем API.
  const selectedYear = Number(year.value)
  if (!Number.isInteger(selectedYear) || selectedYear < 2000 || selectedYear > 2100) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  convertResult.value = null
  convertFound.value = false
  try {
    // Максимум по умолчанию берётся из профиля предмета; сохранённое значение
    // шкалы (если есть) имеет приоритет.
    const profile = await subjectsApi.profile(subject.value).catch(() => null)
    defaultMaxPrimary.value = profile ? Math.round(profile.max_primary_score) : null

    const list = await api.list(subject.value, Number(year.value))
    const scale = list[0]
    if (scale) {
      rows.value = scale.rows.map(row => ({ primary_score: row.primary_score, test_score: row.test_score }))
      maxPrimary.value = scale.max_primary_score ?? defaultMaxPrimary.value ?? undefined
      hasScale.value = scale.rows.length > 0
    } else {
      rows.value = []
      maxPrimary.value = defaultMaxPrimary.value ?? undefined
      hasScale.value = false
    }
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить шкалу')
  } finally {
    loading.value = false
  }
}

function nextPrimary(): number {
  const used = rows.value.map(row => Number(row.primary_score)).filter(n => Number.isFinite(n))
  const max = used.length ? Math.max(...used) : -1
  return max + 1
}

function addRow() {
  rows.value.push({ primary_score: nextPrimary(), test_score: null })
}

function removeRow(index: number) {
  rows.value.splice(index, 1)
}

/** Разбор вставленного текста вида «первичный тестовый» (пробел, таб, ; или ,). */
function applyBulk() {
  const parsed: EditableScaleRow[] = []
  const invalid: string[] = []
  for (const line of bulkText.value.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed) {
      continue
    }
    const parts = trimmed.split(/[\s;,]+/)
    if (parts.length < 2) {
      invalid.push(trimmed)
      continue
    }
    const primary = Number(parts[0])
    const test = Number(parts[1])
    if (!Number.isInteger(primary) || !Number.isInteger(test) || primary < 0 || test < 0) {
      invalid.push(trimmed)
      continue
    }
    parsed.push({ primary_score: primary, test_score: test })
  }
  if (invalid.length) {
    errorMessage.value = `Не разобраны строки: ${invalid.slice(0, 3).join(' | ')}${invalid.length > 3 ? '…' : ''}`
    return
  }
  if (!parsed.length) {
    errorMessage.value = 'Не найдено ни одной строки «первичный тестовый»'
    return
  }
  errorMessage.value = ''
  rows.value = parsed
  bulkText.value = ''
  toast.add({ title: 'Шкала заполнена', description: `Строк: ${parsed.length}. Не забудьте сохранить.`, color: 'primary' })
}

/**
 * Проверка перед отправкой: повторяет правила backend (уникальные первичные,
 * баллы в диапазонах, тестовый балл не убывает). Возвращает либо текст ошибки,
 * либо нормализованные строки, готовые к отправке.
 */
function validate():
  | { ok: false, error: string }
  | { ok: true, rows: { primary_score: number, test_score: number }[] } {
  if (!rows.value.length) {
    return { ok: false, error: 'Шкала пуста — добавьте хотя бы одну строку (или сохраните, чтобы очистить)' }
  }
  const max = normalizedMaxPrimary()
  if (max != null && (!Number.isInteger(max) || max < 0 || max > 1000)) {
    return { ok: false, error: 'Максимум первичного балла должен быть целым числом от 0 до 1000' }
  }
  const seen = new Set<number>()
  const normalized: { primary_score: number, test_score: number }[] = []
  for (const row of rows.value) {
    const primary = Number(row.primary_score)
    const test = Number(row.test_score)
    if (!Number.isInteger(primary) || primary < 0) {
      return { ok: false, error: 'Первичный балл должен быть целым неотрицательным числом' }
    }
    if (!Number.isInteger(test) || test < 0 || test > 100) {
      return { ok: false, error: 'Тестовый балл должен быть целым числом от 0 до 100' }
    }
    if (max != null && primary > max) {
      return { ok: false, error: `Первичный балл ${primary} превышает максимум шкалы (${max})` }
    }
    if (seen.has(primary)) {
      return { ok: false, error: `Первичный балл ${primary} повторяется` }
    }
    seen.add(primary)
    normalized.push({ primary_score: primary, test_score: test })
  }
  normalized.sort((a, b) => a.primary_score - b.primary_score)
  for (let i = 1; i < normalized.length; i += 1) {
    if (normalized[i]!.test_score < normalized[i - 1]!.test_score) {
      return { ok: false, error: 'Тестовый балл не должен уменьшаться с ростом первичного' }
    }
  }
  return { ok: true, rows: normalized }
}

async function save() {
  errorMessage.value = ''
  const result = validate()
  if (!result.ok) {
    errorMessage.value = result.error
    return
  }

  saving.value = true
  try {
    const saved = await api.replace(
      subject.value,
      Number(year.value),
      result.rows,
      normalizedMaxPrimary()
    )
    rows.value = saved.rows.map(row => ({ primary_score: row.primary_score, test_score: row.test_score }))
    maxPrimary.value = saved.max_primary_score ?? defaultMaxPrimary.value ?? undefined
    hasScale.value = saved.rows.length > 0
    toast.add({ title: 'Шкала сохранена', description: `Строк: ${saved.rows.length}`, color: 'success' })
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить шкалу')
  } finally {
    saving.value = false
  }
}

async function runConvert() {
  if (convertPrimary.value == null || subject.value === '') {
    return
  }
  converting.value = true
  errorMessage.value = ''
  try {
    const result = await api.convert(subject.value, Number(year.value), Number(convertPrimary.value))
    convertResult.value = result.test_score
    convertFound.value = true
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось перевести балл')
  } finally {
    converting.value = false
  }
}

function clearScale() {
  rows.value = []
  toast.add({ title: 'Строки очищены', description: 'Нажмите «Сохранить», чтобы очистить шкалу' })
}

// Удаление сохранённой шкалы: backend поддерживает полную замену пустым набором.
const deleteOpen = ref(false)
const deleting = ref(false)

async function removeScale() {
  deleteOpen.value = false
  deleting.value = true
  errorMessage.value = ''
  try {
    // null сбрасывает и сохранённый максимум: после удаления действует профиль.
    await api.replace(subject.value, Number(year.value), [], null)
    rows.value = []
    maxPrimary.value = defaultMaxPrimary.value ?? undefined
    hasScale.value = false
    toast.add({ title: 'Шкала удалена', color: 'success' })
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось удалить шкалу')
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  await loadSubjects()
  await loadScale()
})

watch(subject, () => {
  loadScale()
})
watch(year, () => {
  loadScale()
})
</script>

<template>
  <div class="space-y-6">
    <div>
      <h1 class="text-xl font-semibold text-highlighted">
        Шкала перевода
      </h1>
      <p class="text-sm text-muted">
        Соответствие «первичный балл → тестовый балл» для предмета и года. Шкала
        задаётся целиком: сохранение полностью заменяет прежний набор. Максимум
        первичного балла настраивается здесь же и сохраняется вместе со шкалой.
      </p>
    </div>

    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Сбросить', icon: 'i-lucide-x', color: 'error', variant: 'ghost', onClick: () => (errorMessage = '') }]"
    />

    <UCard>
      <div class="flex flex-col gap-4 sm:flex-row sm:items-end">
        <UFormField
          label="Предмет"
          class="w-full sm:w-72"
        >
          <USelect
            v-model="subject"
            :items="subjectItems"
            :disabled="!subjectItems.length"
            icon="i-lucide-book-open"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Год экзамена"
          class="w-full sm:w-40"
        >
          <UInput
            v-model.number="year"
            type="number"
            :min="2000"
            :max="2100"
            icon="i-lucide-calendar"
            class="w-full"
          />
        </UFormField>

        <UFormField
          label="Максимум первичного балла"
          class="w-full sm:w-56"
          :hint="defaultMaxPrimary != null ? `по профилю: ${defaultMaxPrimary}` : undefined"
        >
          <UInput
            v-model.number="maxPrimary"
            type="number"
            min="0"
            max="1000"
            icon="i-lucide-target"
            :placeholder="defaultMaxPrimary != null ? String(defaultMaxPrimary) : 'из профиля'"
            class="w-full"
          />
        </UFormField>

        <UButton
          label="Загрузить"
          icon="i-lucide-refresh-cw"
          color="neutral"
          variant="subtle"
          :loading="loading"
          @click="loadScale"
        />
      </div>

      <div class="mt-4 flex flex-wrap items-center gap-2 text-sm">
        <UBadge
          v-if="hasScale"
          label="Шкала задана"
          color="success"
          variant="subtle"
          icon="i-lucide-check"
        />
        <UBadge
          v-else
          label="Шкала не задана"
          color="warning"
          variant="subtle"
          icon="i-lucide-triangle-alert"
        />
      </div>
    </UCard>

    <UCard>
      <template #header>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 class="font-semibold text-highlighted">
              Таблица перевода
            </h2>
            <p class="text-sm text-muted">
              Первичный балл → тестовый балл. Тестовый балл не должен убывать с ростом первичного.
            </p>
          </div>
          <div class="flex items-center gap-2">
            <UButton
              label="Добавить строку"
              icon="i-lucide-plus"
              color="neutral"
              variant="subtle"
              size="sm"
              @click="addRow"
            />
            <UButton
              label="Сохранить"
              icon="i-lucide-save"
              color="primary"
              :loading="saving"
              :disabled="!canSave"
              @click="save"
            />
            <UButton
              label="Удалить шкалу"
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              :disabled="!hasScale || deleting"
              @click="deleteOpen = true"
            />
          </div>
        </div>
      </template>

      <div
        v-if="loading"
        class="flex items-center justify-center py-10"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-6 animate-spin text-muted"
        />
      </div>

      <div
        v-else
        class="overflow-hidden rounded-lg border border-default"
      >
        <table class="w-full text-sm">
          <thead class="bg-elevated/50 text-muted">
            <tr>
              <th class="px-3 py-2 text-left font-medium">
                Первичный балл
              </th>
              <th class="px-3 py-2 text-left font-medium">
                Тестовый балл
              </th>
              <th class="px-3 py-2" />
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, index) in rows"
              :key="index"
              class="border-t border-default"
            >
              <td class="px-3 py-2">
                <UInput
                  v-model.number="row.primary_score"
                  type="number"
                  min="0"
                  :max="rowMaxPrimary"
                  class="w-28"
                />
              </td>
              <td class="px-3 py-2">
                <UInput
                  v-model.number="row.test_score"
                  type="number"
                  min="0"
                  max="100"
                  class="w-28"
                />
              </td>
              <td class="px-3 py-2 text-right">
                <UButton
                  icon="i-lucide-trash-2"
                  color="error"
                  variant="ghost"
                  size="xs"
                  @click="removeRow(index)"
                />
              </td>
            </tr>
            <tr v-if="!rows.length">
              <td
                colspan="3"
                class="px-3 py-8 text-center text-muted"
              >
                Строк нет. Добавьте строки или вставьте таблицу ниже.
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>

    <UCard>
      <template #header>
        <h2 class="font-semibold text-highlighted">
          Быстрый ввод
        </h2>
      </template>
      <p class="text-sm text-muted mb-2">
        Вставьте строки вида <code class="font-mono">первичный тестовый</code> — по одной
        в строке (разделитель — пробел, точка с запятой или запятая). Значения заменят
        текущую таблицу.
      </p>
      <UTextarea
        v-model="bulkText"
        :rows="4"
        class="w-full font-mono"
        placeholder="0 0&#10;1 4&#10;2 7&#10;..."
      />
      <div class="mt-3 flex flex-wrap gap-2">
        <UButton
          label="Заполнить из текста"
          icon="i-lucide-clipboard-paste"
          color="primary"
          variant="subtle"
          :disabled="!bulkText.trim()"
          @click="applyBulk"
        />
        <UButton
          label="Добавить строку"
          icon="i-lucide-plus"
          color="neutral"
          variant="ghost"
          @click="addRow"
        />
        <UButton
          label="Очистить таблицу"
          icon="i-lucide-eraser"
          color="error"
          variant="ghost"
          :disabled="!rows.length"
          @click="clearScale"
        />
      </div>
    </UCard>

    <UCard>
      <template #header>
        <div>
          <h2 class="font-semibold text-highlighted">
            Проверка перевода
          </h2>
          <p class="text-sm text-muted">
            Перевод считается по сохранённой шкале (сначала сохраните изменения).
          </p>
        </div>
      </template>
      <div class="flex flex-wrap items-end gap-3">
        <UFormField label="Первичный балл">
          <UInput
            v-model.number="convertPrimary"
            type="number"
            min="0"
            class="w-32"
          />
        </UFormField>
        <UButton
          label="Перевести"
          icon="i-lucide-arrow-right"
          color="neutral"
          variant="outline"
          :loading="converting"
          :disabled="convertPrimary == null || subject === '' || !yearValid"
          @click="runConvert"
        />
        <div
          v-if="convertFound"
          class="text-sm"
        >
          <span
            v-if="convertResult != null"
            class="font-semibold text-highlighted"
          >
            Тестовый балл: {{ convertResult }}
          </span>
          <span
            v-else
            class="text-muted"
          >
            Шкала для этого предмета и года не задана
          </span>
        </div>
      </div>
    </UCard>

    <ConfirmModal
      v-model:open="deleteOpen"
      title="Удалить шкалу?"
      :description="`Шкала для предмета «${subject}» и года ${year} будет удалена целиком.`"
      confirm-label="Удалить шкалу"
      confirm-color="error"
      :loading="deleting"
      @confirm="removeScale"
    />
  </div>
</template>
