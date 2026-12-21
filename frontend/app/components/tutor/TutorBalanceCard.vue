<script setup lang="ts">
import type { TutorBalance } from '~/types/api'

import { tutorBalanceFrom, tutorBalanceLabel } from '~/utils/tutor'

/** Карточка остатка цели: оплачено − списано = осталось (или долг). */
const props = defineProps<{
  title?: string
  balance: TutorBalance | null | undefined
  loading?: boolean
}>()

const value = computed(() => tutorBalanceFrom(props.balance))
const label = computed(() => tutorBalanceLabel(props.balance))
</script>

<template>
  <UCard>
    <template #header>
      <h3
        v-if="props.title"
        class="font-semibold text-highlighted"
      >
        {{ props.title }}
      </h3>
    </template>

    <div
      v-if="props.loading"
      class="flex items-center justify-center py-6"
    >
      <UIcon
        name="i-lucide-loader-circle"
        class="size-6 animate-spin text-muted"
      />
    </div>

    <div
      v-else
      class="space-y-3"
    >
      <div class="grid gap-3 sm:grid-cols-3">
        <div class="rounded-xl border border-default bg-elevated/40 p-3">
          <p class="text-xs uppercase tracking-wide text-muted">
            Оплачено
          </p>
          <p class="mt-1 text-2xl font-semibold text-highlighted">
            {{ value.paid }}
          </p>
        </div>
        <div class="rounded-xl border border-default bg-elevated/40 p-3">
          <p class="text-xs uppercase tracking-wide text-muted">
            Списано
          </p>
          <p class="mt-1 text-2xl font-semibold text-highlighted">
            {{ value.deducted }}
          </p>
        </div>
        <div class="rounded-xl border border-default bg-elevated/40 p-3">
          <p class="text-xs uppercase tracking-wide text-muted">
            Осталось
          </p>
          <p
            class="mt-1 text-2xl font-semibold"
            :class="value.remaining < 0 ? 'text-error' : 'text-success'"
          >
            {{ value.remaining }}
          </p>
        </div>
      </div>
      <UBadge
        :label="label.label"
        :color="label.color"
        variant="subtle"
      />
    </div>
  </UCard>
</template>
