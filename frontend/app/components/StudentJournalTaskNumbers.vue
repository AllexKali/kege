<script setup lang="ts">
import type { StudentJournalTaskNumber } from '~/types/api'

defineProps<{
  tasks: StudentJournalTaskNumber[]
}>()

function percent(task: StudentJournalTaskNumber): number {
  return Math.round((task.correct_share ?? 0) * 100)
}

function percentTextClass(task: StudentJournalTaskNumber): string {
  const value = percent(task)
  if (value >= 80) return 'text-emerald-700'
  if (value >= 50) return 'text-amber-700'
  return 'text-rose-700'
}

function cardClass(task: StudentJournalTaskNumber): string {
  const value = percent(task)
  if (value >= 80) return 'border-emerald-200 bg-emerald-50/60'
  if (value >= 50) return 'border-amber-200 bg-amber-50/60'
  return 'border-rose-200 bg-rose-50/60'
}
</script>

<template>
  <div class="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
    <div
      v-for="task in tasks"
      :key="task.number"
      class="rounded-lg border p-2 transition-colors"
      :class="cardClass(task)"
    >
      <div class="flex items-center justify-between gap-2">
        <span class="font-medium text-slate-900">№{{ task.number }}</span>
        <span
          class="font-semibold tabular-nums"
          :class="percentTextClass(task)"
        >{{ percent(task) }}%</span>
      </div>
      <p class="mt-1 text-xs text-slate-500">
        верно {{ task.correct }} из {{ task.total }} (решено {{ task.solved }})
      </p>
      <p
        v-if="(task.pending_count ?? 0) > 0"
        class="mt-1 text-xs text-slate-600"
      >
        На проверке: {{ task.pending_count ?? 0 }}
      </p>
    </div>
  </div>
</template>
