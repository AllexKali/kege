<script setup lang="ts">
import type { ChartData, ChartOptions } from 'chart.js'
import { Doughnut } from 'vue-chartjs'

import '~/utils/chartSetup'

withDefaults(defineProps<{
  data: ChartData<'doughnut'>
  options?: ChartOptions<'doughnut'>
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
    <Doughnut
      :data="data"
      :options="options"
    />
  </div>
</template>
