<script setup lang="ts">
/**
 * Панель выставления баллов по критериям рубрики (ТЗ, раздел 10.2).
 *
 * Критерий ``checklist``: преподаватель отмечает элементы эталона, баллы
 * считаются по шкале (``checklistScore``). Критерий ``deduction``: балл
 * выбирается вручную от 0 до максимума. Итог — сумма баллов критериев.
 */
import { computed } from 'vue'

import type { ReviewAnnotation, ReviewCriterionScore } from '~/types/api'
import type { ReviewCriterionLike } from '~/utils/review'
import { checklistScore, scoreOptions, sumScores } from '~/utils/review'

const props = withDefaults(defineProps<{
  criteria: ReviewCriterionLike[]
  points: number[]
  checked?: number[][]
  annotations?: ReviewAnnotation[]
  criterionScores?: ReviewCriterionScore[]
  disabled?: boolean
}>(), {
  checked: () => [],
  annotations: () => [],
  criterionScores: () => [],
  disabled: false
})

const emit = defineEmits<{
  'update:points': [value: number[]]
  'update:checked': [value: number[][]]
}>()

const optionsFor = computed(() =>
  props.criteria.map(criterion => scoreOptions(Number(criterion.max_points) || 0))
)

const total = computed(() => sumScores(props.points.map(value => ({ points: value }))))
const maxTotal = computed(() =>
  props.criteria.reduce((sum, criterion) => sum + (Number(criterion.max_points) || 0), 0)
)

/** Отметки элементов, выровненные по списку критериев. */
function normalizedChecked(): number[][] {
  return props.criteria.map((_, index) => [...(props.checked[index] ?? [])].sort((a, b) => a - b))
}

function isChecked(criterionIndex: number, elementIndex: number): boolean {
  return (props.checked[criterionIndex] ?? []).includes(elementIndex)
}

function toggleElement(criterionIndex: number, elementIndex: number) {
  const criterion = props.criteria[criterionIndex]
  if (!criterion) {
    return
  }
  const checked = normalizedChecked()
  const set = new Set(checked[criterionIndex])
  if (set.has(elementIndex)) {
    set.delete(elementIndex)
  } else {
    set.add(elementIndex)
  }
  checked[criterionIndex] = [...set].sort((a, b) => a - b)

  emit('update:checked', checked)
  const nextPoints = [...props.points]
  nextPoints[criterionIndex] = checklistScore(criterion, checked[criterionIndex]!.length)
  emit('update:points', nextPoints)
}

function setPoints(index: number, raw: string) {
  const next = [...props.points]
  next[index] = Number(raw)
  emit('update:points', next)
}

function annotationsFor(criterion: ReviewCriterionLike): ReviewAnnotation[] {
  return props.annotations.filter(annotation =>
    (criterion.id && annotation.criterion_id === criterion.id)
    || (annotation.criterion_title && annotation.criterion_title === criterion.title)
  )
}

function savedScoreFor(criterion: ReviewCriterionLike): ReviewCriterionScore | undefined {
  return props.criterionScores.find(score =>
    (criterion.id && score.criterion_id === criterion.id)
    || (criterion.code && score.criterion_code === criterion.code)
    || score.criterion_title === criterion.title
  )
}
</script>

<template>
  <div class="space-y-4">
    <div
      v-for="(criterion, index) in criteria"
      :key="criterion.id ?? index"
      class="space-y-2 rounded-lg border border-default p-3"
    >
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div class="min-w-0">
          <p class="text-sm font-medium text-highlighted">
            <span
              v-if="criterion.code"
              class="mr-1 font-mono text-xs text-muted"
            >{{ criterion.code }}</span>
            {{ criterion.title }}
          </p>
          <p class="mt-0.5 text-xs text-muted">
            Максимум {{ criterion.max_points }} балл(ов)
          </p>
        </div>

        <span
          v-if="criterion.mode === 'checklist'"
          class="rounded-md bg-elevated/60 px-2 py-1 text-sm font-medium text-highlighted"
        >
          {{ points[index] ?? 0 }} / {{ criterion.max_points }}
        </span>
        <label
          v-else
          class="flex items-center gap-2 text-sm"
        >
          <span class="text-muted">Балл</span>
          <select
            class="rounded-md border border-default bg-default px-2 py-1 text-sm text-highlighted disabled:opacity-60"
            :value="String(points[index] ?? 0)"
            :disabled="disabled"
            :aria-label="`Балл: ${criterion.title}`"
            @change="setPoints(index, ($event.target as HTMLSelectElement).value)"
          >
            <option
              v-for="option in optionsFor[index]"
              :key="option"
              :value="String(option)"
            >
              {{ option }}
            </option>
          </select>
        </label>
      </div>

      <!-- checklist: отметки элементов эталона, автоподсчёт по шкале -->
      <ul
        v-if="criterion.mode === 'checklist'"
        class="space-y-1"
      >
        <li
          v-for="(element, elementIndex) in (criterion.elements ?? [])"
          :key="elementIndex"
          class="flex items-start gap-2 text-sm"
        >
          <input
            :id="`el-${index}-${elementIndex}`"
            type="checkbox"
            class="mt-0.5 size-4 shrink-0 accent-primary disabled:opacity-60"
            :checked="isChecked(index, elementIndex)"
            :disabled="disabled"
            @change="toggleElement(index, elementIndex)"
          >
          <label
            :for="`el-${index}-${elementIndex}`"
            class="text-toned"
          >{{ element.label }}</label>
        </li>
        <li
          v-if="!(criterion.elements ?? []).length"
          class="text-xs text-muted"
        >
          Элементы эталона не заданы.
        </li>
      </ul>

      <ul
        v-if="annotationsFor(criterion).length"
        class="space-y-1 text-xs text-muted"
      >
        <li
          v-for="annotation in annotationsFor(criterion)"
          :key="annotation.id"
          class="flex items-start gap-1"
        >
          <UIcon
            name="i-lucide-message-square-warning"
            class="mt-0.5 size-3.5 shrink-0 text-warning"
          />
          <span>
            <span v-if="annotation.points_delta">−{{ annotation.points_delta }} · </span>{{ annotation.reason || 'замечание' }}
            <span
              v-if="annotation.quote"
              class="italic"
            >«{{ annotation.quote }}»</span>
          </span>
        </li>
      </ul>
      <UAlert
        v-if="savedScoreFor(criterion)?.reconciled === false"
        color="warning"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        title="Расхождение в журнале замечаний"
        description="Сумма снятых баллов не совпадает с разницей максимума и выставленного балла."
      />
    </div>

    <p
      v-if="!criteria.length"
      class="text-sm text-warning"
    >
      У задания нет рубрики — сначала заполните критерии в конструкторе.
    </p>

    <div
      v-else
      class="flex items-center justify-between rounded-lg bg-elevated/60 px-3 py-2"
    >
      <span class="text-sm text-muted">Итог по критериям</span>
      <span class="text-lg font-semibold text-highlighted">{{ total }} / {{ maxTotal }}</span>
    </div>
  </div>
</template>
