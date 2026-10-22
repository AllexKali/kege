<script setup lang="ts">
/** Карточка графика: заголовок, пояснение и слот с графиком. */
defineProps<{
  title: string
  subtitle?: string
  icon?: string
}>()
</script>

<template>
  <UCard>
    <template #header>
      <div class="flex items-start justify-between gap-3">
        <div class="min-w-0">
          <h3 class="flex items-center gap-2 font-semibold text-highlighted">
            <UIcon
              v-if="icon"
              :name="icon"
              class="size-4 shrink-0 text-muted"
            />
            <span class="truncate">{{ title }}</span>
          </h3>
          <p
            v-if="subtitle"
            class="mt-1 text-xs text-muted"
          >
            {{ subtitle }}
          </p>
        </div>
        <slot name="actions" />
      </div>
    </template>
    <slot />
  </UCard>
</template>
