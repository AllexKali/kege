<script setup lang="ts">
import { computed } from 'vue'
import type { DynamicsHeatmapTask } from '~/types/api'
import {
  heatmapCellHint,
  heatmapCellText,
  heatmapCellTone,
  heatmapRowKey,
  heatmapTaskTitle,
  sortHeatmapTasks
} from '~/utils/analyticsDynamics'

/**
 * Таблица/тепловая карта «номер задания × вариант» (ТЗ №3, этап 2).
 *
 * Ключ строки — `subject:test_template_id:task_id:position` с backend, поэтому
 * одинаковые номера из разных вариантов и предметов не сливаются, а повтор задания
 * в одном варианте различается позицией. В строке — сырые баллы и сырой %,
 * mastery выводится отдельно, «на проверке» не входит в знаменатель.
 */
const props = withDefaults(defineProps<{
  tasks: DynamicsHeatmapTask[]
  gradedObservations?: number
  pendingObservations?: number
}>(), {
  gradedObservations: 0,
  pendingObservations: 0
})

const rows = computed(() => sortHeatmapTasks(props.tasks))

/** Больше одного варианта/предмета в срезе — подписываем строки вариантом. */
const showVariant = computed(() =>
  new Set(rows.value.map(task => `${task.subject}:${task.test_template_id}`)).size > 1
)

function masteryText(task: DynamicsHeatmapTask): string {
  if (task.mastery_percent == null) {
    return 'mastery: —'
  }
  return `mastery: ${task.mastery_percent.toLocaleString('ru-RU', { maximumFractionDigits: 0 })}%`
}
</script>

<template>
  <div class="space-y-2">
    <UCollapsible>
      <UButton
        label="Как рассчитаны показатели"
        icon="i-lucide-info"
        color="neutral"
        variant="ghost"
        size="xs"
        trailing-icon="i-lucide-chevron-down"
        aria-label="Как рассчитаны показатели тепловой карты заданий"
      />
      <template #content>
        <p class="text-xs text-muted">
          Сырой процент = набранные баллы / максимум оценённых; «на проверке» в знаменатель не входит.
          Mastery показан отдельной колонкой и не смешивается с сырым процентом.
          Отдельных строк на каждый вариант: {{ rows.length }} · наблюдений в знаменателе:
          {{ gradedObservations }} · на проверке: {{ pendingObservations }}.
        </p>
      </template>
    </UCollapsible>

    <div
      v-if="!rows.length"
      class="rounded-lg border border-dashed border-default px-4 py-8 text-center text-sm text-muted"
      role="status"
    >
      Нет данных по номерам заданий за выбранный период.
    </div>

    <div
      v-else
      class="overflow-x-auto"
    >
      <table class="w-full border-collapse text-sm">
        <caption class="sr-only">
          Успешность по номерам заданий: сырые баллы, сырой процент, mastery отдельно, число ответов на проверке и знаменатель.
        </caption>
        <thead>
          <tr class="text-muted">
            <th
              scope="col"
              class="px-2 py-2 text-left font-medium"
            >
              Задание
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
              title="Набранные баллы / максимум оценённых заданий"
            >
              Сырой балл
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Сырой %
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Верно
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Частично
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Неверно
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Нет ответа
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              На проверке
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              В знаменателе
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
              title="Оценка владения рассчитывается отдельно от сырого процента"
            >
              Mastery (отдельно)
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Учеников
            </th>
            <th
              scope="col"
              class="px-2 py-2 text-right font-medium"
            >
              Попыток
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="task in rows"
            :key="heatmapRowKey(task)"
            class="border-t border-default"
          >
            <th
              scope="row"
              class="px-2 py-2 text-left align-top font-normal whitespace-nowrap"
              :title="heatmapCellHint(task)"
            >
              <span class="font-medium text-highlighted">№{{ task.number }}</span>
              <span
                v-if="showVariant"
                class="block max-w-44 truncate text-xs text-muted"
              >
                {{ task.variant_title ?? `Вариант #${task.test_template_id}` }}
              </span>
              <span class="sr-only">{{ heatmapTaskTitle(task) }}</span>
            </th>
            <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
              <span
                class="rounded px-1.5 py-0.5"
                :class="heatmapCellTone(task)"
              >
                {{ heatmapCellText(task) }}
              </span>
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.raw_score_percent == null ? '—' : `${task.raw_score_percent.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%` }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.correct_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.partial_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.incorrect_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.no_answer_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono text-info">
              {{ task.pending_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.graded_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono text-muted">
              {{ masteryText(task) }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.students_count }}
            </td>
            <td class="px-2 py-2 text-right font-mono">
              {{ task.attempts_count }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
