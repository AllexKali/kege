<script setup lang="ts">
import type { StudentJournalTaskNumber } from '~/types/api'

defineProps<{
  tasks: StudentJournalTaskNumber[]
}>()
</script>

<template>
  <div class="grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
    <div
      v-for="task in tasks"
      :key="task.number"
      class="rounded-lg border border-slate-200 bg-slate-50 p-2"
    >
      <div class="flex items-center justify-between gap-2">
        <span class="font-medium text-slate-900">№{{ task.number }}</span>
        <span class="text-slate-700">{{ Math.round(task.correct_share * 100) }}%</span>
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
