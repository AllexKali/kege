<script setup lang="ts">
/**
 * Редактор сложного плана (Часть 2, обществознание, №24): дерево «пункты и
 * подпункты». Ученик добавляет, удаляет и переносит пункты, заполняет
 * подпункты; счётчики помогают самопроверке структуры (ТЗ, раздел 9.1).
 *
 * Значение — массив пунктов `PlanPoint[]`. Компонент не хранит состояние:
 * на каждое изменение наружу уходит новый массив.
 */
import { computed } from 'vue'

import type { PlanPoint } from '../utils/answerWidgets'
import { moveItem, planCounts } from '../utils/answerWidgets'

const props = withDefaults(defineProps<{
  modelValue?: PlanPoint[] | null
  disabled?: boolean
  readonly?: boolean
}>(), {
  modelValue: () => [],
  disabled: false,
  readonly: false
})

const emit = defineEmits<{
  'update:modelValue': [value: PlanPoint[]]
}>()

const points = computed<PlanPoint[]>(() => props.modelValue ?? [])
const locked = computed(() => props.disabled || props.readonly)
const counts = computed(() => planCounts(points.value))

function clone(): PlanPoint[] {
  return points.value.map(point => ({
    text: point.text ?? '',
    children: (point.children ?? []).map(child => ({ text: child.text ?? '' }))
  }))
}

function commit(next: PlanPoint[]) {
  emit('update:modelValue', next)
}

function addPoint() {
  const next = clone()
  next.push({ text: '', children: [] })
  commit(next)
}

function removePoint(index: number) {
  const next = clone()
  next.splice(index, 1)
  commit(next)
}

function movePoint(index: number, delta: number) {
  commit(moveItem(clone(), index, index + delta))
}

function setPointText(index: number, value: string) {
  const next = clone()
  const point = next[index]
  if (point) {
    point.text = value
  }
  commit(next)
}

function addSubPoint(index: number) {
  const next = clone()
  const point = next[index]
  if (point) {
    point.children.push({ text: '' })
  }
  commit(next)
}

function removeSubPoint(index: number, subIndex: number) {
  const next = clone()
  const point = next[index]
  if (point) {
    point.children.splice(subIndex, 1)
  }
  commit(next)
}

function setSubPointText(index: number, subIndex: number, value: string) {
  const next = clone()
  const point = next[index]
  const sub = point?.children[subIndex]
  if (point && sub) {
    sub.text = value
  }
  commit(next)
}
</script>

<template>
  <div class="space-y-3">
    <p class="text-xs text-gray-500">
      Пунктов: {{ counts.points }}, подпунктов: {{ counts.subpoints }}
    </p>

    <div
      v-for="(point, index) in points"
      :key="index"
      class="rounded-md border border-gray-200 p-3"
    >
      <div class="flex items-start gap-2">
        <span class="mt-2 w-6 shrink-0 text-center text-sm font-medium text-gray-500">
          {{ index + 1 }}.
        </span>
        <input
          type="text"
          class="min-w-0 flex-1 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm disabled:bg-gray-100"
          :value="point.text"
          placeholder="Пункт плана"
          :disabled="locked"
          :aria-label="`Пункт ${index + 1}`"
          @input="setPointText(index, ($event.target as HTMLInputElement).value)"
        >
        <div
          v-if="!readonly"
          class="flex shrink-0 gap-1"
        >
          <button
            type="button"
            class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
            :disabled="disabled || index === 0"
            :aria-label="`Поднять пункт ${index + 1}`"
            @click="movePoint(index, -1)"
          >
            ↑
          </button>
          <button
            type="button"
            class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
            :disabled="disabled || index === points.length - 1"
            :aria-label="`Опустить пункт ${index + 1}`"
            @click="movePoint(index, 1)"
          >
            ↓
          </button>
          <button
            type="button"
            class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
            :disabled="disabled"
            :aria-label="`Удалить пункт ${index + 1}`"
            @click="removePoint(index)"
          >
            ✕
          </button>
        </div>
      </div>

      <div class="mt-2 space-y-2 pl-8">
        <div
          v-for="(sub, subIndex) in point.children"
          :key="subIndex"
          class="flex items-center gap-2"
        >
          <input
            type="text"
            class="min-w-0 flex-1 rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm disabled:bg-gray-100"
            :value="sub.text"
            placeholder="Подпункт"
            :disabled="locked"
            :aria-label="`Подпункт ${index + 1}.${subIndex + 1}`"
            @input="setSubPointText(index, subIndex, ($event.target as HTMLInputElement).value)"
          >
          <button
            v-if="!readonly"
            type="button"
            class="shrink-0 rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
            :disabled="disabled"
            :aria-label="`Удалить подпункт ${index + 1}.${subIndex + 1}`"
            @click="removeSubPoint(index, subIndex)"
          >
            ✕
          </button>
        </div>
        <button
          v-if="!readonly"
          type="button"
          class="rounded border border-gray-300 px-2 py-1 text-xs disabled:opacity-40"
          :disabled="disabled"
          :aria-label="`Добавить подпункт к пункту ${index + 1}`"
          @click="addSubPoint(index)"
        >
          + подпункт
        </button>
      </div>
    </div>

    <button
      v-if="!readonly"
      type="button"
      class="rounded-md border border-gray-300 px-3 py-2 text-sm disabled:opacity-40"
      :disabled="disabled"
      @click="addPoint"
    >
      + пункт плана
    </button>
  </div>
</template>
