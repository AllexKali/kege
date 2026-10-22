<script setup lang="ts">
import type { ChartData, ChartOptions } from 'chart.js'
import { Line } from 'vue-chartjs'

import '~/utils/chartSetup'

withDefaults(defineProps<{
  data: ChartData<'line'>
  options?: ChartOptions<'line'>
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
    <Line
      :data="data"
      :options="options"
    />
  </div>
</template>
