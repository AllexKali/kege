<script setup lang="ts">
import type { ChartData, ChartOptions } from 'chart.js'
import { Scatter } from 'vue-chartjs'

import '~/utils/chartSetup'

withDefaults(defineProps<{
  data: ChartData<'scatter'>
  options?: ChartOptions<'scatter'>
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
    <Scatter
      :data="data"
      :options="options"
    />
  </div>
</template>
