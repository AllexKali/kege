<script setup lang="ts">
import { computed, ref } from 'vue'

import type { ReviewAnnotation } from '~/types/api'

const props = withDefaults(defineProps<{
  src: string
  filename: string
  attachmentId: string
  annotations?: ReviewAnnotation[]
  activeId?: string | null
  editingId?: string | null
  disabled?: boolean
}>(), {
  annotations: () => [],
  activeId: null,
  editingId: null,
  disabled: false
})

const emit = defineEmits<{
  region: [value: { attachmentId: string, x: number, y: number, width: number, height: number }]
  hover: [value: string | null]
}>()

const zoom = ref(1)
const rotation = ref(0)
const pinnedId = ref<string | null>(null)
const baseWidth = 640
const natural = ref({ w: 1, h: 1 })

function onLoad(event: Event) {
  const image = event.target as HTMLImageElement
  if (image.naturalWidth && image.naturalHeight) {
    natural.value = { w: image.naturalWidth, h: image.naturalHeight }
  }
}

const aspect = computed(() => natural.value.h / natural.value.w || 1)
const baseHeight = computed(() => baseWidth * aspect.value)
const stageWidth = computed(() => baseWidth * zoom.value)
const stageHeight = computed(() => baseHeight.value * zoom.value)

const drawing = ref(false)
const draft = ref<{ x: number, y: number, w: number, h: number } | null>(null)
const start = ref<{ x: number, y: number } | null>(null)
const stageRef = ref<HTMLElement | null>(null)

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

function toNormalized(event: PointerEvent): { x: number, y: number } | null {
  const stage = stageRef.value
  if (!stage) {
    return null
  }
  const rect = stage.getBoundingClientRect()
  const cx = rect.left + rect.width / 2
  const cy = rect.top + rect.height / 2
  const dx = event.clientX - cx
  const dy = event.clientY - cy
  const rad = -rotation.value * Math.PI / 180
  const lx = dx * Math.cos(rad) - dy * Math.sin(rad)
  const ly = dx * Math.sin(rad) + dy * Math.cos(rad)
  const x = (lx + stageWidth.value / 2) / stageWidth.value
  const y = (ly + stageHeight.value / 2) / stageHeight.value
  return { x: clamp(x, 0, 1), y: clamp(y, 0, 1) }
}

function onPointerDown(event: PointerEvent) {
  if (props.disabled) {
    return
  }
  const target = event.target as HTMLElement | null
  if (target?.closest('.region-box')) {
    return
  }
  const point = toNormalized(event)
  if (!point) {
    return
  }
  drawing.value = true
  start.value = point
  draft.value = { x: point.x, y: point.y, w: 0, h: 0 }
  stageRef.value?.setPointerCapture(event.pointerId)
}

function onPointerMove(event: PointerEvent) {
  if (!drawing.value || !start.value) {
    return
  }
  const point = toNormalized(event)
  if (!point) {
    return
  }
  const x = Math.min(start.value.x, point.x)
  const y = Math.min(start.value.y, point.y)
  const w = Math.abs(point.x - start.value.x)
  const h = Math.abs(point.y - start.value.y)
  draft.value = { x, y, w, h }
}

function onPointerUp() {
  if (!drawing.value) {
    return
  }
  drawing.value = false
  const rect = draft.value
  draft.value = null
  start.value = null
  if (rect && rect.w > 0.02 && rect.h > 0.02) {
    emit('region', {
      attachmentId: props.attachmentId,
      x: rect.x,
      y: rect.y,
      width: rect.w,
      height: rect.h
    })
  }
}

function zoomIn() {
  zoom.value = Math.min(4, zoom.value + 0.25)
}

function zoomOut() {
  zoom.value = Math.max(0.5, zoom.value - 0.25)
}

function rotate() {
  rotation.value = (rotation.value + 90) % 360
}

function resetView() {
  zoom.value = 1
  rotation.value = 0
}

function toggleRegion(id: string) {
  pinnedId.value = pinnedId.value === id ? null : id
  emit('hover', pinnedId.value)
}

const regions = computed(() => props.annotations.filter(item => item.attachment_id === props.attachmentId))
</script>

<template>
  <div class="space-y-2">
    <div class="flex flex-wrap items-center gap-2 text-xs">
      <span class="font-medium text-highlighted">{{ filename }}</span>
      <div class="ml-auto flex items-center gap-1">
        <UButton
          size="xs"
          color="neutral"
          variant="ghost"
          icon="i-lucide-zoom-out"
          aria-label="Уменьшить изображение"
          :disabled="zoom <= 0.5"
          @click="zoomOut"
        />
        <span class="w-12 text-center text-muted">{{ Math.round(zoom * 100) }}%</span>
        <UButton
          size="xs"
          color="neutral"
          variant="ghost"
          icon="i-lucide-zoom-in"
          aria-label="Увеличить изображение"
          :disabled="zoom >= 4"
          @click="zoomIn"
        />
        <UButton
          size="xs"
          color="neutral"
          variant="ghost"
          icon="i-lucide-rotate-cw"
          aria-label="Повернуть изображение"
          @click="rotate"
        />
        <UButton
          size="xs"
          color="neutral"
          variant="ghost"
          icon="i-lucide-refresh-cw"
          aria-label="Сбросить масштаб и поворот"
          @click="resetView"
        />
      </div>
    </div>

    <div class="overflow-auto rounded-lg border border-default bg-elevated/20 p-2">
      <div
        class="relative inline-block"
        :style="{ width: `${stageWidth}px`, height: `${stageHeight}px` }"
      >
        <div
          ref="stageRef"
          class="relative cursor-crosshair select-none"
          :style="{ width: `${stageWidth}px`, height: `${stageHeight}px`, transform: `rotate(${rotation}deg)` }"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerUp"
        >
          <img
            :src="src"
            :alt="filename"
            class="pointer-events-none block"
            :style="{ width: `${stageWidth}px`, height: `${stageHeight}px` }"
            @load="onLoad"
          >

          <div
            v-for="annotation in regions"
            :key="annotation.id"
            class="region-box absolute border-2"
            :class="activeId === annotation.id
              ? 'border-yellow-400 bg-yellow-400/25'
              : 'border-sky-400 bg-sky-400/10'"
            :style="{
              left: `${(annotation.image_x ?? 0) * 100}%`,
              top: `${(annotation.image_y ?? 0) * 100}%`,
              width: `${(annotation.image_width ?? 0) * 100}%`,
              height: `${(annotation.image_height ?? 0) * 100}%`
            }"
            :data-annotation-id="annotation.id"
            :tabindex="0"
            role="button"
            :aria-label="`Область замечания: ${annotation.comment || annotation.reason || 'замечание'}`"
            @mouseenter="pinnedId !== annotation.id && emit('hover', annotation.id)"
            @mouseleave="pinnedId === null && emit('hover', null)"
            @click="toggleRegion(annotation.id)"
            @keydown.enter.prevent="toggleRegion(annotation.id)"
            @keydown.space.prevent="toggleRegion(annotation.id)"
          />

          <div
            v-if="draft"
            class="pointer-events-none absolute border-2 border-dashed border-yellow-400 bg-yellow-400/20"
            :style="{
              left: `${draft.x * 100}%`,
              top: `${draft.y * 100}%`,
              width: `${draft.w * 100}%`,
              height: `${draft.h * 100}%`
            }"
          />
        </div>
      </div>
    </div>

    <p
      v-if="props.disabled"
      class="text-xs text-muted"
    >
      Проверка завершена — рамки только для просмотра.
    </p>
    <p
      v-else
      class="text-xs text-muted"
    >
      Перетащите мышью по изображению, чтобы выделить область и оставить комментарий.
    </p>
  </div>
</template>
