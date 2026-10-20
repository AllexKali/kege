<script setup lang="ts">
/**
 * Редактор задания конструктора (Этап 3, ТЗ раздел 8).
 *
 * Динамическая форма по `answer_type`: разметка ответа и стратегия проверки
 * подставляются из `TaskSpecEditor` / `ScoringConfigEditor`. При смене типа
 * разметка сбрасывается к значениям по умолчанию. Перед сохранением форма
 * валидируется локально (`validateTaskSpec`) и показывает ошибки.
 */
import { computed, reactive, ref, watch } from 'vue'

import type { StimulusResponse, TaskCreate } from '~/types/api'
import {
  ANSWER_TYPES,
  defaultAnswerSpec,
  defaultScoringConfig,
  isAutoGraded,
  needsKey,
  validateTaskSpec
} from '~/utils/taskSpec'

const props = defineProps<{
  subject: string
  stimuli: StimulusResponse[]
  /** Номер задания в профиле предмета (для подсказок). */
  examNumber?: number | null
}>()

const emit = defineEmits<{
  save: [task: TaskCreate]
  cancel: []
}>()

interface TaskDraft {
  exam_number: number
  part: number
  answer_type: string
  text: string
  key: string
  comment: string
  solve_text: string
  max_score: number | null
  stimulus_id: string
  answer_spec: Record<string, unknown> | null
  scoring_config: Record<string, unknown> | null
}

const draft = reactive<TaskDraft>({
  exam_number: props.examNumber ?? 1,
  part: 1,
  answer_type: 'text',
  text: '',
  key: '',
  comment: '',
  solve_text: '',
  max_score: null,
  stimulus_id: '',
  answer_spec: null,
  scoring_config: null
})

// `USelect` работает со скалярным значением (а не с объектом пункта), поэтому
// держим отдельные writable-модели для необязательных полей формы.
const partModel = computed<number>({
  get: () => draft.part,
  set: (value: number) => {
    draft.part = value
  }
})

const answerTypeModel = computed<string>({
  get: () => draft.answer_type,
  set: (value: string) => {
    draft.answer_type = value
  }
})

const stimulusIdModel = computed<string>({
  get: () => draft.stimulus_id,
  set: (value: string) => {
    draft.stimulus_id = value
  }
})

const errors = ref<string[]>([])
const showErrors = ref(false)

// При смене типа ответа сбрасываем разметку и стратегию к значениям по умолчанию.
watch(
  () => draft.answer_type,
  (answerType) => {
    draft.answer_spec = defaultAnswerSpec(answerType)
    draft.scoring_config = defaultScoringConfig(answerType, draft.max_score)
  }
)

const autoGraded = computed(() => isAutoGraded(draft.answer_type))
const keyRequired = computed(() => needsKey(draft.answer_type))

const answerTypeOptions: { value: string, label: string }[] = ANSWER_TYPES.map(item => ({
  value: item.value,
  label: `${item.label}${item.auto ? '' : ' (вручную)'}`
}))

function validate(): boolean {
  errors.value = validateTaskSpec({
    answer_type: draft.answer_type,
    answer_spec: draft.answer_spec,
    scoring_config: draft.scoring_config,
    key: draft.key
  })
  return errors.value.length === 0
}

function submit() {
  if (!validate()) {
    showErrors.value = true
    return
  }
  const task: TaskCreate = {
    exam_number: draft.exam_number ?? 1,
    part: draft.part ?? 1,
    answer_type: draft.answer_type ?? 'text',
    text: draft.text,
    key: draft.key,
    comment: draft.comment,
    solve_text: draft.solve_text,
    max_score: draft.max_score,
    stimulus_id: draft.stimulus_id || null,
    answer_spec: draft.answer_spec,
    scoring_config: draft.scoring_config
  }
  // Для ручной проверки стратегия не нужна.
  if (!autoGraded.value) {
    task.scoring_config = null
  }
  emit('save', task)
}
</script>

<template>
  <form
    class="space-y-5"
    @submit.prevent="submit"
  >
    <UAlert
      v-if="showErrors && errors.length"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      title="Проверьте задание"
    >
      <ul class="ml-4 list-disc space-y-1 text-sm">
        <li
          v-for="(message, index) in errors"
          :key="index"
        >
          {{ message }}
        </li>
      </ul>
    </UAlert>

    <div class="grid gap-4 sm:grid-cols-3">
      <UFormField
        label="Номер задания"
        name="exam_number"
        required
      >
        <UInput
          v-model.number="draft.exam_number"
          type="number"
          min="1"
        />
      </UFormField>

      <UFormField
        label="Часть"
        name="part"
        required
      >
        <USelect
          v-model="partModel"
          :items="[
            { value: 1, label: 'Часть 1 (краткий ответ)' },
            { value: 2, label: 'Часть 2 (развёрнутый)' }
          ]"
        />
      </UFormField>

      <UFormField
        label="Тип ответа"
        name="answer_type"
        required
      >
        <USelect
          v-model="answerTypeModel"
          :items="answerTypeOptions"
        />
      </UFormField>
    </div>

    <UFormField
      label="Условие задания"
      name="text"
      required
    >
      <TinyRichEditor
        v-model="draft.text"
        placeholder="Условие задания…"
      />
    </UFormField>

    <UFormField
      v-if="keyRequired"
      label="Правильный ответ (ключ)"
      name="key"
      required
      :description="draft.answer_type === 'multi_select'
        ? 'Цифры верных вариантов через пробел или подряд.'
        : 'Строка цифр — правильная позиционная комбинация.'"
    >
      <UInput
        v-model="draft.key"
        placeholder="Например, 4315"
      />
    </UFormField>

    <UFormField
      label="Максимум баллов"
      name="max_score"
    >
      <UInput
        v-model.number="draft.max_score"
        type="number"
        min="0"
        step="0.5"
      />
    </UFormField>

    <UFormField
      label="Группа номеров (общее условие)"
      name="stimulus_id"
      hint="Необязательно"
    >
      <USelect
        v-model="stimulusIdModel"
        :items="[
          { value: '', label: 'Без группы' },
          ...stimuli.map(item => ({
            value: item.id,
            label: item.numbers
              ? `№${item.numbers}${item.title ? ` — ${item.title}` : ''}`
              : (item.title || item.id)
          }))
        ]"
      />
    </UFormField>

    <div v-if="autoGraded">
      <h3 class="mb-2 text-sm font-medium text-highlighted">
        Разметка ответа
      </h3>
      <TaskSpecEditor
        v-model="draft.answer_spec"
        :answer-type="draft.answer_type"
      />
    </div>

    <div v-if="autoGraded">
      <h3 class="mb-2 text-sm font-medium text-highlighted">
        Проверка ответа
      </h3>
      <ScoringConfigEditor
        v-model="draft.scoring_config"
        :answer-type="draft.answer_type"
      />
    </div>

    <UFormField label="Комментарий">
      <UTextarea
        v-model="draft.comment"
        :rows="2"
        placeholder="Комментарий для ученика (необязательно)"
      />
    </UFormField>

    <UFormField label="Решение">
      <UTextarea
        v-model="draft.solve_text"
        :rows="3"
        placeholder="Решение / пояснение (необязательно)"
      />
    </UFormField>

    <div class="flex items-center justify-end gap-2">
      <UButton
        label="Отмена"
        color="neutral"
        variant="ghost"
        @click="emit('cancel')"
      />
      <UButton
        label="Сохранить задание"
        icon="i-lucide-check"
        color="primary"
        type="submit"
      />
    </div>
  </form>
</template>
