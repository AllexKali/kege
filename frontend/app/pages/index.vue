<script setup lang="ts">
// Корневой маршрут: редирект выполняет middleware/auth.global.ts
definePageMeta({ layout: false, public: true })
</script>

<template>
  <div class="min-h-screen flex items-center justify-center">
    <UIcon
      name="i-lucide-loader-circle"
      class="size-8 animate-spin text-muted"
    />
  </div>
</template>
