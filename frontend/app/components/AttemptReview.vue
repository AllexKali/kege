<script setup lang="ts">
import type { AnswerStatus, AttemptDetail } from '~/types/api'

const props = defineProps<{ detail: AttemptDetail }>()

const activeIndex = ref(0)

const palette = computed(() => props.detail.tasks.map((task, index) => ({
  index,
  label: task.order,
  status: task.status,
  answered: (task.user_answer ?? '').trim() !== ''
})))

const activeTask = computed(() => props.detail.tasks[activeIndex.value] ?? null)

interface StatusMeta {
  label: string
  color: 'success' | 'warning' | 'error' | 'neutral'
  icon: string
}

function statusMeta(status: AnswerStatus | null): StatusMeta {
  if (status === 'correct') {
    return { label: 'Верно', color: 'success', icon: 'i-lucide-check' }
  }
  if (status === 'partial') {
    return { label: 'Частично верно', color: 'warning', icon: 'i-lucide-minus' }
  }
  if (status === 'incorrect') {
    return { label: 'Неверно', color: 'error', icon: 'i-lucide-x' }
  }
  return { label: 'Нет ответа', color: 'neutral', icon: 'i-lucide-circle' }
}

function paletteColor(status: AnswerStatus | null, answered: boolean): 'primary' | 'success' | 'warning' | 'error' | 'neutral' {
  if (status === 'correct') {
    return 'success'
  }
  if (status === 'partial') {
    return 'warning'
  }
  if (status === 'incorrect') {
    return 'error'
  }
  return answered ? 'primary' : 'neutral'
}
</script>

<template>
  <div class="space-y-4">
    <div class="flex flex-wrap gap-2">
      <UButton
        v-for="item in palette"
        :key="item.index"
        :label="String(item.label)"
        :color="paletteColor(item.status, item.answered)"
        :variant="item.index === activeIndex ? 'solid' : 'subtle'"
        size="sm"
        :aria-label="`Задание ${item.label}`"
        @click="activeIndex = item.index"
      />
    </div>

    <div
      v-if="activeTask"
      class="space-y-4 border-t border-default pt-4"
    >
      <div class="flex flex-wrap items-center gap-2">
        <UBadge
          :label="`Задание ${activeTask.order}`"
          color="primary"
          variant="subtle"
        />
        <UBadge
          :label="statusMeta(activeTask.status).label"
          :color="statusMeta(activeTask.status).color"
          :icon="statusMeta(activeTask.status).icon"
          variant="subtle"
        />
        <UBadge
          v-if="activeTask.max_points > 1"
          :label="`${activeTask.points ?? 0} из ${activeTask.max_points} баллов`"
          color="neutral"
          variant="subtle"
        />
      </div>

      <!-- eslint-disable vue/no-v-html -->
      <div
        class="task-content text-sm leading-relaxed text-toned space-y-2 [&_img]:max-w-full [&_img]:rounded-lg [&_pre]:overflow-auto [&_pre]:rounded [&_pre]:bg-elevated [&_pre]:p-2 [&_table]:w-full [&_table]:text-sm [&_td]:border [&_td]:border-default [&_td]:p-1"
        v-html="renderTaskHtml(activeTask.text)"
      />
      <!-- eslint-enable vue/no-v-html -->

      <div
        v-if="activeTask.files.length"
        class="flex flex-wrap gap-2"
      >
        <a
          v-for="file in activeTask.files"
          :key="file.id"
          :href="fileDownloadUrl(file.id)"
          target="_blank"
          rel="noopener noreferrer"
          class="inline-flex items-center gap-2 rounded-lg border border-default px-3 py-2 text-sm text-toned hover:bg-elevated/60 transition-colors"
        >
          <UIcon
            :name="isImageFile(file.name) ? 'i-lucide-image' : 'i-lucide-file'"
            class="size-4 text-muted"
          />
          <span class="max-w-56 truncate">{{ file.name }}</span>
        </a>
      </div>

      <div class="grid gap-2 text-sm sm:grid-cols-2">
        <p class="text-muted">
          Ваш ответ:
          <span class="font-mono whitespace-pre-line text-highlighted">{{ formatAnswerLines(activeTask.user_answer) || '—' }}</span>
        </p>
        <p
          v-if="activeTask.key != null"
          class="text-muted"
        >
          Правильный:
          <span class="font-mono whitespace-pre-line text-success">{{ formatAnswerLines(activeTask.key) }}</span>
        </p>
      </div>
    </div>
  </div>
</template>
