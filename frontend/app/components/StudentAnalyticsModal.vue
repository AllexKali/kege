<script setup lang="ts">
/**
 * Карточка успеваемости ученика (ТЗ, раздел 12).
 *
 * Показывает сводку (всего попыток, сдано, средний и средний тестовый балл) и
 * журнал всех попыток ученика. Доступна учителю/админу из аналитики и списка
 * учеников; данные приходят из `GET /api/v1/analytics/students/{id}`.
 */
import type { StudentAnalytics, Subject } from '~/types/api'
import {
  assignmentModeLabel,
  attemptStatusColor,
  attemptStatusLabel,
  attemptStatusTitle
} from '~/utils/attemptStats'

const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  studentId?: string | null
  username?: string | null
}>()

const analyticsApi = useAnalyticsApi()
const subjectsApi = useSubjectsApi()

const loading = ref(false)
const errorMessage = ref('')
const data = ref<StudentAnalytics | null>(null)
const subjects = ref<Subject[]>([])

/** Средний тестовый балл по попыткам, где шкала перевода настроена. */
const averageTestScore = computed(() => {
  const scored = (data.value?.attempts ?? [])
    .map(attempt => attempt.test_score)
    .filter((value): value is number => value != null)
  if (!scored.length) {
    return null
  }
  return Math.round(scored.reduce((sum, value) => sum + value, 0) / scored.length)
})

async function loadSubjects() {
  if (subjects.value.length) {
    return
  }
  try {
    subjects.value = await subjectsApi.list()
  } catch {
    subjects.value = []
  }
}

async function load() {
  const id = props.studentId
  if (!id) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  data.value = null
  try {
    data.value = await analyticsApi.student(id)
    void loadSubjects()
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить успеваемость')
  } finally {
    loading.value = false
  }
}

watch(open, (value) => {
  if (value) {
    void load()
  }
})

// Смена ученика при открытой карточке (переход из таблицы в таблицу).
watch(() => props.studentId, () => {
  if (open.value) {
    void load()
  }
})

/** Название предмета попытки; прочерк, если предмет неизвестен. */
function attemptSubject(subject: string | null): string {
  return subject ? subjectName(subject, subjects.value) : '—'
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="data ? `Успеваемость: ${data.username}` : (username ? `Успеваемость: ${username}` : 'Успеваемость ученика')"
    description="Все попытки ученика, средний первичный и тестовый балл."
    :ui="{ content: 'max-w-3xl' }"
  >
    <template #body>
      <div
        v-if="loading"
        class="flex items-center justify-center py-10"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-6 animate-spin text-muted"
        />
      </div>

      <UAlert
        v-else-if="errorMessage"
        color="error"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        :description="errorMessage"
        :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: () => load() }]"
      />

      <div
        v-else-if="data"
        class="space-y-5"
      >
        <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-highlighted">
              {{ data.total_attempts }}
            </p>
            <p class="text-xs text-muted">
              всего попыток
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-success">
              {{ data.finished_attempts }}
            </p>
            <p class="text-xs text-muted">
              завершено физически
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-highlighted">
              {{ data.stat_eligible_attempts_count }}
            </p>
            <p class="text-xs text-muted">
              учитывается в статистике (завершённые попытки и черновики тренажёра)
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-info">
              {{ data.draft_attempts_count }}
            </p>
            <p class="text-xs text-muted">
              черновики тренажёра (учтены)
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-warning">
              {{ data.live_attempts_count }}
            </p>
            <p class="text-xs text-muted">
              Новая попытка, не в зачёте
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p class="text-2xl font-semibold text-highlighted">
              {{ data.average_score.toLocaleString('ru-RU', { maximumFractionDigits: 1 }) }}
            </p>
            <p class="text-xs text-muted">
              средний балл (учитывается в статистике)
            </p>
          </div>
          <div class="rounded-xl border border-default p-3">
            <p
              class="text-2xl font-semibold"
              :class="averageTestScore == null ? 'text-muted' : 'text-primary'"
            >
              {{ averageTestScore ?? '—' }}
            </p>
            <p class="text-xs text-muted">
              средний тестовый
            </p>
          </div>
        </div>

        <div
          v-if="!data.attempts.length"
          class="py-8 text-center"
        >
          <UIcon
            name="i-lucide-inbox"
            class="size-10 text-muted mx-auto mb-3"
          />
          <p class="text-sm text-muted">
            У ученика пока нет попыток.
          </p>
        </div>

        <div
          v-else
          class="overflow-x-auto"
        >
          <table class="w-full border-separate border-spacing-0 text-sm">
            <thead>
              <tr>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Вариант
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Предмет
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Режим / статус
                </th>
                <th class="px-3 py-2 text-left font-medium text-muted whitespace-nowrap">
                  Дата
                </th>
                <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                  Балл
                </th>
                <th class="px-3 py-2 text-right font-medium text-muted whitespace-nowrap">
                  Тестовый
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="attempt in data.attempts"
                :key="attempt.attempt_id"
                class="border-t border-default"
              >
                <td class="px-3 py-2 text-toned">
                  <span class="inline-flex flex-wrap items-center gap-2">
                    <UBadge
                      v-if="!attempt.is_finished"
                      :label="attemptStatusLabel(attempt)"
                      :color="attemptStatusColor(attempt)"
                      variant="subtle"
                      size="sm"
                      :title="attemptStatusTitle(attempt)"
                    />
                    {{ attempt.variant_title ?? `Вариант #${attempt.test_template_id}` }}
                  </span>
                </td>
                <td class="px-3 py-2 text-muted">
                  {{ attemptSubject(attempt.subject) }}
                </td>
                <td class="px-3 py-2 whitespace-nowrap">
                  <span class="block text-xs text-muted">{{ assignmentModeLabel(attempt.mode) }}</span>
                  <UBadge
                    :label="attemptStatusLabel(attempt)"
                    :color="attemptStatusColor(attempt)"
                    variant="subtle"
                    size="sm"
                    :title="attemptStatusTitle(attempt)"
                  />
                </td>
                <td
                  class="px-3 py-2 text-muted whitespace-nowrap"
                  :title="attempt.is_finished
                    ? 'Дата завершения попытки'
                    : 'Попытка не завершена: показана дата начала; длительность не отображается'"
                >
                  {{ formatDateTime(attempt.finished_at ?? attempt.started_at) }}
                  <span
                    v-if="!attempt.is_finished"
                    class="block text-xs text-muted"
                  >длительность: —</span>
                </td>
                <td
                  class="px-3 py-2 text-right font-mono text-toned"
                  :title="attempt.stat_eligible
                    ? 'Балл учитываемой в статистике попытки (завершённая или черновик тренажёра)'
                    : 'Незавершённая проверочная — не учитывается в статистике'"
                >
                  {{ attempt.score ?? '—' }}
                </td>
                <td
                  class="px-3 py-2 text-right font-mono"
                  :class="attempt.test_score == null ? 'text-muted' : 'text-toned'"
                >
                  {{ attempt.test_score ?? '—' }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </template>
  </UModal>
</template>
