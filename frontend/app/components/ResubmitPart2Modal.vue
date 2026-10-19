<script setup lang="ts">
/**
 * Дописывание/исправление ответов Части 2 после сдачи (ТЗ, раздел 11).
 *
 * Доступно, когда у назначения включён `allow_resubmit_part2`. Показывает только
 * развёрнутые задания варианта, сохраняет их черновиком (`PUT /answers`) — backend
 * снимает прежнюю проверку и отправляет ответы на повторную проверку.
 */
import type { AttemptDetail, AttemptSubmitItem, AttemptSummary } from '~/types/api'
import type { ExtendedAnswer } from '~/utils/answerWidgets'

const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ attempt: AttemptSummary | null }>()
const emit = defineEmits<{ saved: [] }>()

const attemptsApi = useAttemptsApi()
const toast = useToast()

const loading = ref(false)
const saving = ref(false)
const errorMessage = ref('')
const detail = ref<AttemptDetail | null>(null)
const payloads = ref<Record<string, ExtendedAnswer>>({})

/** Только задания Части 2: после сдачи можно менять лишь их. */
const part2Tasks = computed(
  () => (detail.value?.tasks ?? []).filter(task => task.answer_type === 'extended')
)

async function load() {
  const target = props.attempt
  if (!target) {
    return
  }
  loading.value = true
  errorMessage.value = ''
  detail.value = null
  payloads.value = {}
  try {
    const data = await attemptsApi.detail(target.attempt_id)
    detail.value = data
    const restored: Record<string, ExtendedAnswer> = {}
    for (const task of data.tasks) {
      if (task.answer_type !== 'extended') {
        continue
      }
      if (task.payload && typeof task.payload === 'object') {
        restored[task.task_id] = task.payload as ExtendedAnswer
      }
    }
    payloads.value = restored
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось загрузить ответы')
  } finally {
    loading.value = false
  }
}

watch(open, (value) => {
  if (value) {
    void load()
  }
})

function setPayload(taskId: string, value: ExtendedAnswer) {
  payloads.value[taskId] = value
}

async function save() {
  const target = props.attempt
  if (!target) {
    return
  }
  const items: AttemptSubmitItem[] = part2Tasks.value
    .map(task => ({
      task_id: task.task_id,
      user_answer: extendedAnswerPreview(payloads.value[task.task_id]),
      payload: payloads.value[task.task_id] ?? undefined
    }))
    .filter(item => item.user_answer.trim() !== '' || !isExtendedAnswerEmpty(item.payload))
  if (!items.length) {
    toast.add({
      title: 'Нет ответов Части 2',
      description: 'Заполните хотя бы одно развёрнутое задание.',
      color: 'warning'
    })
    return
  }
  saving.value = true
  errorMessage.value = ''
  try {
    const res = await attemptsApi.saveDraft(target.attempt_id, items)
    toast.add({
      title: 'Ответы Части 2 сохранены',
      description: res.resubmitted
        ? 'Работа отправлена на повторную проверку преподавателю.'
        : 'Изменения сохранены.',
      color: 'success'
    })
    open.value = false
    emit('saved')
  } catch (err) {
    errorMessage.value = apiErrorMessage(err, 'Не удалось сохранить ответы')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    title="Изменить ответы Части 2"
    description="После сдачи можно дополнить или исправить развёрнутые ответы. Работа уйдёт на повторную проверку преподавателю."
    :ui="{ content: 'max-w-3xl' }"
  >
    <template #body>
      <div
        v-if="loading"
        class="flex items-center justify-center py-10"
      >
        <UIcon
          name="i-lucide-loader-circle"
          class="size-6 animate-spin text-muted"
        />
      </div>

      <UAlert
        v-else-if="errorMessage"
        color="error"
        variant="subtle"
        icon="i-lucide-triangle-alert"
        :description="errorMessage"
        :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', color: 'error', variant: 'outline', onClick: load }]"
      />

      <div
        v-else-if="detail && !part2Tasks.length"
        class="py-6 text-center"
      >
        <UIcon
          name="i-lucide-info"
          class="size-9 text-muted mx-auto mb-3"
        />
        <p class="font-medium text-highlighted">
          В этом варианте нет заданий Части 2
        </p>
        <p class="text-sm text-muted mt-1">
          Менять можно только развёрнутые ответы, проверяемые по критериям.
        </p>
      </div>

      <div
        v-else-if="detail"
        class="space-y-5"
      >
        <div
          v-for="task in part2Tasks"
          :key="task.task_id"
          class="space-y-2 rounded-xl border border-default p-3"
        >
          <div class="flex flex-wrap items-center gap-2">
            <UBadge
              :label="`Задание ${task.order}`"
              color="primary"
              variant="subtle"
            />
            <UBadge
              v-if="task.status === 'pending_review'"
              label="Было на проверке"
              color="warning"
              icon="i-lucide-clock"
              variant="subtle"
            />
            <UBadge
              v-else-if="task.status === 'correct' || task.status === 'partial' || task.status === 'incorrect'"
              :label="task.points != null ? `${task.points} из ${task.max_points} баллов` : 'Оценено'"
              color="neutral"
              variant="subtle"
            />
          </div>

          <AnswerExtended
            :spec="task.answer_spec"
            :model-value="payloads[task.task_id] ?? null"
            @update:model-value="setPayload(task.task_id, $event)"
          />
        </div>
      </div>
    </template>

    <template #footer>
      <div class="flex w-full items-center justify-between gap-3">
        <span class="text-sm text-muted">
          Заданий Части 2: {{ part2Tasks.length }}
        </span>
        <div class="flex gap-2">
          <UButton
            label="Отмена"
            color="neutral"
            variant="ghost"
            @click="open = false"
          />
          <UButton
            label="Сохранить"
            icon="i-lucide-save"
            color="primary"
            :loading="saving"
            :disabled="loading || !part2Tasks.length"
            @click="save"
          />
        </div>
      </div>
    </template>
  </UModal>
</template>
