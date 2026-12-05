import type { ChartOptions } from 'chart.js'

/**
 * Общие цвета и опции графиков аналитики.
 *
 * Здесь только типы Chart.js (импорт стирается при сборке), поэтому модуль можно
 * безопасно использовать в SSR-разметке страницы. Сами графики — в
 * компонентах `*.client.vue`: Chart.js требует DOM.
 */
export const CHART_COLORS = {
  primary: '#3b82f6',
  primarySoft: 'rgba(59, 130, 246, 0.72)',
  success: '#22c55e',
  successSoft: 'rgba(34, 197, 94, 0.72)',
  warning: '#f59e0b',
  warningSoft: 'rgba(245, 158, 11, 0.72)',
  error: '#ef4444',
  errorSoft: 'rgba(239, 68, 68, 0.72)',
  muted: '#94a3b8',
  mutedSoft: 'rgba(148, 163, 184, 0.35)',
  purple: '#a855f7',
  purpleSoft: 'rgba(168, 85, 247, 0.72)',
  teal: '#14b8a6',
  tealSoft: 'rgba(20, 184, 166, 0.72)'
} as const

const GRID_COLOR = 'rgba(148, 163, 184, 0.22)'
const TICK_COLOR = '#94a3b8'

const TOOLTIP = {
  backgroundColor: 'rgba(15, 23, 42, 0.92)',
  titleColor: '#f8fafc',
  bodyColor: '#e2e8f0',
  padding: 10,
  cornerRadius: 8,
  displayColors: true
}

interface BarOptionsParams {
  horizontal?: boolean
  stacked?: boolean
  showLegend?: boolean
  minY?: number
  maxY?: number
  suggestedMax?: number
  yTitle?: string
  integerTicks?: boolean
}

/**
 * Опции столбчатых графиков (обычных, составных и горизонтальных).
 *
 * `minY` нужен для знакопеременных рядов (например, Δ к базе): при явной
 * нижней границе Chart.js перестаёт прижимать шкалу к нулю.
 */
export function barChartOptions(params: BarOptionsParams = {}): ChartOptions<'bar'> {
  const {
    horizontal = false,
    stacked = false,
    showLegend = false,
    minY,
    maxY,
    suggestedMax,
    yTitle,
    integerTicks = true
  } = params

  const valueAxis = {
    beginAtZero: minY == null,
    stacked,
    min: minY,
    max: maxY,
    suggestedMax,
    grid: { color: GRID_COLOR },
    border: { display: false },
    ticks: {
      color: TICK_COLOR,
      precision: integerTicks ? 0 : undefined,
      callback: (value: string | number) =>
        typeof value === 'number' ? value.toLocaleString('ru-RU') : value
    },
    title: yTitle ? { display: true, text: yTitle, color: TICK_COLOR } : undefined
  }

  const categoryAxis = {
    stacked,
    grid: { display: false },
    border: { display: false },
    ticks: { color: TICK_COLOR, autoSkip: true, maxRotation: 0 }
  }

  return {
    responsive: true,
    maintainAspectRatio: false,
    indexAxis: horizontal ? 'y' : 'x',
    interaction: { mode: 'nearest', intersect: false },
    plugins: {
      legend: {
        display: showLegend,
        position: 'bottom',
        labels: { color: TICK_COLOR, boxWidth: 12, boxHeight: 12, usePointStyle: true }
      },
      tooltip: TOOLTIP
    },
    scales: horizontal
      ? { x: valueAxis, y: categoryAxis }
      : { x: categoryAxis, y: valueAxis }
  }
}

interface LineOptionsParams {
  showLegend?: boolean
  dualAxis?: boolean
  maxY?: number
  suggestedMax?: number
}

/** Опции линейных графиков; при `dualAxis` вторая ось справа (тестовый балл). */
export function lineChartOptions(params: LineOptionsParams = {}): ChartOptions<'line'> {
  const { showLegend = true, dualAxis = false, maxY, suggestedMax } = params
  const left = {
    beginAtZero: true,
    max: maxY,
    suggestedMax,
    grid: { color: GRID_COLOR },
    border: { display: false },
    ticks: { color: TICK_COLOR }
  }
  const right = {
    beginAtZero: true,
    position: 'right' as const,
    grid: { drawOnChartArea: false },
    border: { display: false },
    ticks: { color: TICK_COLOR }
  }
  return {
    responsive: true,
    maintainAspectRatio: false,
    interaction: { mode: 'index', intersect: false },
    plugins: {
      legend: {
        display: showLegend,
        position: 'bottom',
        labels: { color: TICK_COLOR, boxWidth: 12, boxHeight: 12, usePointStyle: true }
      },
      tooltip: TOOLTIP
    },
    scales: {
      x: {
        grid: { display: false },
        border: { display: false },
        ticks: { color: TICK_COLOR, maxRotation: 0, autoSkip: true }
      },
      y: left,
      ...(dualAxis ? { y1: right } : {})
    }
  }
}

/** Опции круговой/кольцевой диаграммы. */
export function doughnutChartOptions(): ChartOptions<'doughnut'> {
  return {
    responsive: true,
    maintainAspectRatio: false,
    cutout: '58%',
    plugins: {
      legend: {
        position: 'bottom',
        labels: { color: TICK_COLOR, boxWidth: 12, boxHeight: 12, usePointStyle: true }
      },
      tooltip: TOOLTIP
    }
  }
}

/** Опции точечного графика (время решения × балл). */
export function scatterChartOptions(): ChartOptions<'scatter'> {
  return {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: TOOLTIP
    },
    scales: {
      x: {
        beginAtZero: true,
        grid: { color: GRID_COLOR },
        border: { display: false },
        ticks: { color: TICK_COLOR },
        title: { display: true, text: 'Время решения, мин', color: TICK_COLOR }
      },
      y: {
        beginAtZero: true,
        grid: { color: GRID_COLOR },
        border: { display: false },
        ticks: { color: TICK_COLOR },
        title: { display: true, text: 'Первичный балл', color: TICK_COLOR }
      }
    }
  }
}

export interface Histogram {
  labels: string[]
  counts: number[]
  ranges: Array<{ from: number, to: number }>
}

/**
 * Гистограмма числовых значений.
 *
 * `binSize = 1` — по одному баллу (первичные), для тестовых удобнее шаг 5.
 * Нулевой столбец всегда присутствует: важно видеть, сколько человек набрали 0.
 */
export function histogram(values: number[], binSize = 1, maxValue?: number): Histogram {
  const safeValues = values.filter(value => Number.isFinite(value))
  if (!safeValues.length) {
    return { labels: [], counts: [], ranges: [] }
  }
  const size = Math.max(1, binSize)
  const max = Math.max(0, maxValue ?? Math.max(...safeValues))
  const binCount = Math.floor(max / size) + 1
  const counts = Array.from({ length: binCount }, () => 0)
  for (const value of safeValues) {
    const index = Math.min(binCount - 1, Math.max(0, Math.floor(value / size)))
    counts[index] = (counts[index] ?? 0) + 1
  }

  const labels: string[] = []
  const ranges: Array<{ from: number, to: number }> = []
  for (let index = 0; index < binCount; index += 1) {
    const from = index * size
    const to = Math.min(from + size - 1, max)
    ranges.push({ from, to })
    labels.push(size === 1 || from === to ? String(from) : `${from}–${to}`)
  }
  return { labels, counts, ranges }
}

/** Проценты с запятой и не более одного знака после запятой. */
export function formatPercent(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return '—'
  }
  return `${value.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%`
}

/** Минуты в читаемом виде: 75 → «1 ч 15 мин». */
export function formatMinutes(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) {
    return '—'
  }
  const total = Math.max(0, Math.round(value))
  if (total < 60) {
    return `${total} мин`
  }
  const hours = Math.floor(total / 60)
  const minutes = total % 60
  return minutes ? `${hours} ч ${minutes} мин` : `${hours} ч`
}
