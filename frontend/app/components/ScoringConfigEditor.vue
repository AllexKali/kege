<script setup lang="ts">
/**
 * Редактор `scoring_config` — стратегия проверки и её параметры (ТЗ, раздел 6.1).
 *
 * Параметры зависят от стратегии: у `positional` — таблица errors → score, у
 * `set` — частичный балл и флаг замены, у `exact` — режим short_text.
 */
import { computed } from 'vue'

import { SCORING_STRATEGIES, type ScoringStrategy } from '../utils/taskSpec'

const props = defineProps<{
  modelValue: Record<string, unknown> | null
  answerType: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: Record<string, unknown> | null]
}>()

const config = computed(() => (props.modelValue ?? {}) as Record<string, unknown>)

const strategy = computed(() => String(config.value.strategy ?? ''))

const strategyModel = computed<ScoringStrategy | undefined>({
  get: () => (strategy.value || undefined) as ScoringStrategy | undefined,
  set: (value: ScoringStrategy | undefined) => {
    const next: Record<string, unknown> = { strategy: value ?? 'exact' }
    if (value === 'positional' && !config.value.errors_to_score) {
      next.errors_to_score = { 0: 1 }
    }
    emit('update:modelValue', next)
  }
})

function updateConfig<K extends string>(key: K, value: unknown) {
  emit('update:modelValue', { ...config.value, [key]: value })
}

// ---- errors_to_score (positional) ----
interface ErrorScoreEntry {
  errors: string
  score: string
}

function errorsToScoreEntries(): ErrorScoreEntry[] {
  const raw = config.value.errors_to_score
  if (!raw || typeof raw !== 'object') {
    return []
  }
  const entries = Object.entries(raw as Record<string, unknown>)
  return entries.map(([errors, score]) => ({
    errors: String(errors),
    score: String(score)
  }))
}

function setErrorsToScore(entries: ErrorScoreEntry[]) {
  const table: Record<string, number> = {}
  for (const entry of entries) {
    const errors = Number(entry.errors)
    const score = Number(entry.score)
    if (!Number.isNaN(errors) && !Number.isNaN(score)) {
      table[String(errors)] = score
    }
  }
  updateConfig('errors_to_score', table)
}

function addErrorsRow() {
  setErrorsToScore([...errorsToScoreEntries(), { errors: '0', score: '0' }])
}

function updateErrorsRow(index: number, field: 'errors' | 'score', value: string) {
  const next = errorsToScoreEntries()
  const current = next[index] ?? { errors: '', score: '' }
  next[index] = field === 'errors'
    ? { errors: value, score: current.score }
    : { errors: current.errors, score: value }
  setErrorsToScore(next)
}

function removeErrorsRow(index: number) {
  setErrorsToScore(errorsToScoreEntries().filter((_, filterIndex) => filterIndex !== index))
}

const strategyLabels: Record<string, string> = {
  exact: 'Полное совпадение',
  positional: 'Позиция в позицию',
  set: 'По множеству',
  per_value: 'По значениям (26/27)'
}
</script>

<template>
  <div class="space-y-4">
    <UFormField label="Стратегия проверки">
      <USelect
        v-model="strategyModel"
        :items="SCORING_STRATEGIES.map(value => ({ value, label: strategyLabels[value] ?? value }))"
      />
    </UFormField>

    <!-- positional: errors_to_score -->
    <template v-if="strategy === 'positional'">
      <UFormField
        label="Таблица «ошибки → баллы»"
        description="Сколько баллов за каждое число ошибок. Ключ 0 — полностью верно."
      >
        <div class="space-y-2">
          <div
            v-for="(entry, index) in errorsToScoreEntries()"
            :key="index"
            class="flex items-center gap-2"
          >
            <UInput
              :model-value="entry.errors"
              label="Ошибок"
              type="number"
              class="w-28"
              @update:model-value="updateErrorsRow(index, 'errors', $event)"
            />
            <UInput
              :model-value="entry.score"
              label="Баллы"
              type="number"
              class="w-28"
              @update:model-value="updateErrorsRow(index, 'score', $event)"
            />
            <UButton
              icon="i-lucide-trash-2"
              color="error"
              variant="ghost"
              size="sm"
              :aria-label="`Удалить строку ${index + 1}`"
              @click="removeErrorsRow(index)"
            />
          </div>
          <UButton
            label="Добавить строку"
            icon="i-lucide-plus"
            color="neutral"
            variant="outline"
            size="sm"
            @click="addErrorsRow"
          />
        </div>
      </UFormField>
    </template>

    <!-- set: partial_score + substitution_partial -->
    <template v-else-if="strategy === 'set'">
      <UFormField label="Частичный балл">
        <UInput
          :model-value="String(config.partial_score ?? 0.5)"
          type="number"
          step="0.5"
          @update:model-value="updateConfig('partial_score', Number($event))"
        />
      </UFormField>
      <UCheckbox
        :model-value="Boolean(config.substitution_partial)"
        label="«Один верный заменён на неверный» — частичный балл"
        @update:model-value="updateConfig('substitution_partial', $event)"
      />
    </template>

    <!-- exact: mode для short_text -->
    <template v-else-if="strategy === 'exact' && answerType === 'short_text'">
      <UFormField label="Режим проверки">
        <USelect
          :model-value="String(config.mode ?? 'lenient')"
          :items="[
            { value: 'lenient', label: 'Мягкий (допускаются цифры)' },
            { value: 'strict', label: 'Строгий (числа словами)' }
          ]"
          @update:model-value="updateConfig('mode', $event)"
        />
      </UFormField>
    </template>

    <!-- per_value -->
    <template v-else-if="strategy === 'per_value'">
      <UFormField label="Число верных значений для полного балла">
        <UInput
          :model-value="String(config.values ?? 2)"
          type="number"
          @update:model-value="updateConfig('values', Number($event))"
        />
      </UFormField>
      <UFormField label="Частичный балл">
        <UInput
          :model-value="String(config.partial_score ?? 1)"
          type="number"
          @update:model-value="updateConfig('partial_score', Number($event))"
        />
      </UFormField>
    </template>
  </div>
</template>
