<script setup lang="ts">
import { computed } from 'vue'
import type { ChartData, ChartOptions } from 'chart.js'
import type {
  DynamicsGroupTimePoint,
  DynamicsPeriodGranularity
} from '~/types/api'
import {
  groupTimePointDisplay,
  groupTimeSeriesCaption
} from '~/utils/analyticsDynamics'
import { statEligibleModeLabel } from '~/utils/analyticsOverview'
import {
  CHART_COLORS,
  barChartOptions,
  lineChartOptions
} from '~/utils/charts'

/**
 * Групповая time-series по периодам UTC (ТЗ №3, этап 2).
 *
 * Показывает линию avg_score/completion_rate и столбцы попыток, а также
 * таблицу со всеми периодами, включая пустые. Знаменатели выведены явно:
 * `students_count` — ученики с оценёнными попытками (знаменатель avg_score);
 * `participants_count` — все участники периода, включая только pending;
 * `completed/started` — основа completion_rate (правило `attempt_rule` к нему
 * не применяется).
 */
const props = withDefaults(defineProps<{
  points: DynamicsGroupTimePoint[]
  granularity: DynamicsPeriodGranularity
  mode?: string | null
}>(), {
  mode: 'all'
})

const statEligibleLabel = computed(() => statEligibleModeLabel(props.mode))

const rows = computed(() =>
  props.points.map(point => ({
    point,
    display: groupTimePointDisplay(point, props.granularity)
  }))
)

const labels = computed(() => rows.value.map(row => row.display.periodLabel))

const caption = computed(() =>
  groupTimeSeriesCaption(props.points, props.granularity)
)

const hasLineData = computed(() =>
  props.points.some(point => point.avg_score != null || point.completion_rate != null)
)

const lineData = computed<ChartData<'line'>>(() => ({
  labels: labels.value,
  datasets: [
    {
      label: 'Средний балл (avg_score, stat-eligible, ученики с оценкой), %',
      data: props.points.map(point => point.avg_score),
      borderColor: CHART_COLORS.primary,
      backgroundColor: CHART_COLORS.primary,
      tension: 0.25,
      spanGaps: true,
      pointRadius: 4,
      pointHoverRadius: 6
    },
    {
      label: 'Completion rate (физически завершённые / начатые), %',
      data: props.points.map(point => point.completion_rate),
      borderColor: CHART_COLORS.success,
      backgroundColor: CHART_COLORS.success,
      tension: 0.25,
      spanGaps: true,
      pointRadius: 4,
      pointHoverRadius: 6
    }
  ]
}))

const lineOptions = computed<ChartOptions<'line'>>(() =>
  lineChartOptions({ showLegend: true, maxY: 100 })
)

const barData = computed<ChartData<'bar'>>(() => ({
  labels: labels.value,
  datasets: [
    {
      label: 'В статистике (stat_eligible)',
      data: props.points.map(point => point.stat_eligible),
      backgroundColor: CHART_COLORS.primarySoft,
      borderColor: CHART_COLORS.primary,
      borderWidth: 1,
      borderRadius: 4,
      maxBarThickness: 28
    },
    {
      label: 'Завершено физически',
      data: props.points.map(point => point.completed),
      backgroundColor: CHART_COLORS.successSoft,
      borderColor: CHART_COLORS.success,
      borderWidth: 1,
      borderRadius: 4,
      maxBarThickness: 28
    },
    {
      label: 'Черновики тренажёра',
      data: props.points.map(point => point.trainer_drafts),
      backgroundColor: CHART_COLORS.warningSoft,
      borderColor: CHART_COLORS.warning,
      borderWidth: 1,
      borderRadius: 4,
      maxBarThickness: 28
    },
    {
      label: 'Live-only (не в зачёте)',
      data: props.points.map(point => point.live),
      backgroundColor: CHART_COLORS.mutedSoft,
      borderColor: CHART_COLORS.muted,
      borderWidth: 1,
      borderRadius: 4,
      maxBarThickness: 28
    }
  ]
}))

const barOptions = computed<ChartOptions<'bar'>>(() =>
  barChartOptions({ showLegend: true, integerTicks: true, yTitle: 'Попытки' })
)
</script>

<template>
  <div
    data-testid="dynamics-group-time-series"
    class="space-y-4"
  >
    <AnalyticsChartCard
      title="Динамика группы по периодам"
      :subtitle="caption"
      icon="i-lucide-calendar-range"
    >
      <template v-if="points.length">
        <AnalyticsLineChart
          v-if="hasLineData"
          :data="lineData"
          :options="lineOptions"
          :height="300"
        />
        <div
          v-else
          class="rounded-lg border border-dashed border-default px-4 py-8 text-center text-sm text-muted"
          role="status"
        >
          За выбранный период нет оценённых попыток: avg_score и completion_rate не определены.
        </div>

        <div class="mt-4">
          <p class="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">
            Попытки по периодам: статистика, физическое завершение, черновики тренажёра и live-only
          </p>
          <AnalyticsBarChart
            :data="barData"
            :options="barOptions"
            :height="240"
          />
        </div>
      </template>
      <div
        v-else
        class="rounded-lg border border-dashed border-default px-4 py-8 text-center text-sm text-muted"
        role="status"
      >
        За выбранный период данных по группе нет. Проверьте период, режим и правило попыток.
      </div>
    </AnalyticsChartCard>

    <UCard v-if="points.length">
      <template #header>
        <div class="min-w-0">
          <h2 class="font-semibold text-highlighted">
            Периоды группы
          </h2>
          <p class="mt-1 text-xs text-muted">
            Все периоды UTC подряд, включая пустые. Пустой период не считается нулевым баллом:
            avg_score и completion_rate показываются как «—».
          </p>
        </div>
      </template>

      <div class="overflow-x-auto">
        <table class="w-full text-sm">
          <caption class="sr-only">
            Групповая динамика по периодам: период, попытки, ученики с оценкой
            (знаменатель avg_score), все участники периода, средний балл,
            stat-eligible попытки ({{ statEligibleLabel }}), начатые попытки, completion rate.
          </caption>
          <thead>
            <tr class="text-muted">
              <th
                scope="col"
                class="px-2 py-2 text-left font-medium"
              >
                Период
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                :title="`Stat-eligible попытки (${statEligibleLabel}), выбранные правилом attempt_rule`"
              >
                Попыток (правило)
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="students_count — ученики с оценёнными выбранными попытками периода; знаменатель avg_score"
              >
                Ученики с оценкой (avg)
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="participants_count — все участники периода с выбранными попытками, включая только pending; в знаменатель avg_score не входят"
              >
                Участники
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="avg_score — среднее по ученикам (students_count) от сырого процента выбранных правилом попыток периода"
              >
                Средний балл
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="Физически завершённые / начатые попытки периода — знаменатель completion_rate"
              >
                Завершено (физ.) / начато
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="Черновики тренажёра периода: учтены в статистике, но не завершены физически"
              >
                Черновики тренажёра
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="Live-only незавершённые exam/simulation: показаны отдельно и не входят в статистику"
              >
                Live-only (не в зачёте)
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                :title="`Попытки в статистике: ${statEligibleLabel}`"
              >
                В статистике
              </th>
              <th
                scope="col"
                class="px-2 py-2 text-right font-medium"
                title="completed / started × 100 по физически завершённым; правило attempt_rule не применяется"
              >
                Completion rate
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in rows"
              :key="row.display.key"
              class="border-t border-default"
              :class="row.display.isEmpty ? 'text-muted' : ''"
              :data-empty="row.display.isEmpty ? 'true' : 'false'"
            >
              <th
                scope="row"
                class="px-2 py-2 text-left font-normal whitespace-nowrap"
              >
                <span class="font-medium text-highlighted">{{ row.display.periodLabel }}</span>
                <span
                  v-if="row.display.isEmpty"
                  class="ml-2 text-xs text-muted"
                >пустой период</span>
              </th>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.attemptsText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.studentsText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.participantsText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.avgScoreText }}
              </td>
              <td class="px-2 py-2 text-right font-mono whitespace-nowrap">
                {{ row.display.completionFractionText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.trainerDraftsText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.liveText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.statEligibleText }}
              </td>
              <td class="px-2 py-2 text-right font-mono">
                {{ row.display.completionRateText }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UCard>
  </div>
</template>
