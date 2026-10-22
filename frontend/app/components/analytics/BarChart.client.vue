<script setup lang="ts">
import type { ChartData, ChartOptions } from 'chart.js'
import { Bar } from 'vue-chartjs'

import '~/utils/chartSetup'

withDefaults(defineProps<{
  data: ChartData<'bar'>
  options?: ChartOptions<'bar'>
  height?: number
}>(), {
  options: undefined,
  height: 260
})
</script>

<template>
  <div
    class="relative w-full"
    :style="{ height: `${height}px` }"
  >
    <Bar
      :data="data"
      :options="options"
    />
  </div>
</template>
