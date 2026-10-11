<script setup lang="ts">
defineProps<{
  title: string
  description?: string
  icon?: string
  features?: string[]
}>()
</script>

<template>
  <div>
    <div class="flex items-start gap-4">
      <div
        v-if="icon"
        class="hidden sm:flex items-center justify-center size-12 rounded-xl bg-primary/10 text-primary shrink-0"
      >
        <UIcon
          :name="icon"
          class="size-6"
        />
      </div>
      <div>
        <h1 class="text-2xl font-bold text-highlighted">
          {{ title }}
        </h1>
        <p
          v-if="description"
          class="text-muted mt-1"
        >
          {{ description }}
        </p>
      </div>
    </div>

    <UAlert
      class="mt-6"
      icon="i-lucide-hammer"
      color="warning"
      variant="subtle"
      title="Раздел в разработке"
      description="Каркас интерфейса готов, бизнес-логика появится в следующих итерациях."
    />

    <UCard
      v-if="features && features.length"
      class="mt-6"
    >
      <template #header>
        <h3 class="font-semibold text-highlighted">
          Запланированные возможности
        </h3>
      </template>

      <ul class="space-y-3">
        <li
          v-for="feature in features"
          :key="feature"
          class="flex items-start gap-3"
        >
          <UIcon
            name="i-lucide-circle-check"
            class="size-5 text-primary mt-0.5 shrink-0"
          />
          <span class="text-sm text-toned">{{ feature }}</span>
        </li>
      </ul>
    </UCard>
  </div>
</template>
