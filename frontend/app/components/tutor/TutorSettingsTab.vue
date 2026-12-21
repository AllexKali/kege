<script setup lang="ts">
import type { TutorExpiredPaymentPolicy, TutorLessonStatus } from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import {
  defaultTutorSettings,
  TUTOR_DEDUCTABLE_STATUSES,
  TUTOR_EXPIRED_POLICY_OPTIONS,
  TUTOR_LESSON_STATUS_OPTIONS
} from '~/utils/tutor'

/** Per-teacher правила: поведение истёкших оплат и списывающие статусы. */
const api = useTutorApi()
const toast = useToast()

const policy = ref<TutorExpiredPaymentPolicy>('warning_only')
const deductingStatuses = ref<TutorLessonStatus[]>(defaultTutorSettings().deducting_statuses)
const loading = ref(false)
const saving = ref(false)
const errorMessage = ref('')
const saveError = ref('')

const statusItems = computed(() => TUTOR_DEDUCTABLE_STATUSES.map(status => ({
  label: TUTOR_LESSON_STATUS_OPTIONS.find(item => item.value === status)?.label ?? status,
  value: status
})))

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    const settings = await api.settings()
    policy.value = settings.expired_payment_policy
    deductingStatuses.value = settings.deducting_statuses ?? []
  } catch {
    const defaults = defaultTutorSettings()
    policy.value = defaults.expired_payment_policy
    deductingStatuses.value = defaults.deducting_statuses
    errorMessage.value = 'Не удалось загрузить настройки'
  } finally {
    loading.value = false
  }
}

async function save() {
  saveError.value = ''
  saving.value = true
  try {
    const updated = await api.updateSettings({
      expired_payment_policy: policy.value,
      deducting_statuses: deductingStatuses.value
    })
    policy.value = updated.expired_payment_policy
    deductingStatuses.value = updated.deducting_statuses ?? deductingStatuses.value
    toast.add({ title: 'Настройки сохранены', color: 'success' })
  } catch (err) {
    saveError.value = apiErrorMessage(err, 'Не удалось сохранить настройки')
  } finally {
    saving.value = false
  }
}

defineExpose({ save, load })

onMounted(load)
</script>

<template>
  <div class="space-y-4">
    <UAlert
      v-if="errorMessage"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="errorMessage"
      :actions="[{ label: 'Повторить', icon: 'i-lucide-refresh-cw', onClick: load }]"
    />
    <UAlert
      v-if="saveError"
      color="error"
      variant="subtle"
      icon="i-lucide-triangle-alert"
      :description="saveError"
    />

    <div class="grid gap-4 lg:grid-cols-2">
      <UCard>
        <template #header>
          <h2 class="font-semibold text-highlighted">
            Срок оплаты
          </h2>
        </template>
        <div
          v-if="loading"
          class="flex items-center justify-center py-8"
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
          <UFormField
            label="Поведение после истечения срока"
            name="expiredPaymentPolicy"
          >
            <USelect
              v-model="policy"
              :items="TUTOR_EXPIRED_POLICY_OPTIONS"
              class="w-full"
            />
          </UFormField>
          <p class="text-sm text-muted">
            {{ TUTOR_EXPIRED_POLICY_OPTIONS.find(item => item.value === policy)?.description }}
          </p>
          <p class="text-sm text-muted">
            Пустой срок означает бессрочную оплату. У истёкшей оплаты показывается предупреждение «Срок оплаты истёк» в списке и форме.
          </p>
        </div>
      </UCard>

      <UCard>
        <template #header>
          <h2 class="font-semibold text-highlighted">
            Списание занятий
          </h2>
        </template>
        <div
          v-if="loading"
          class="flex items-center justify-center py-8"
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
          <UFormField label="Списывать занятие при статусе">
            <UCheckboxGroup
              v-model="deductingStatuses"
              :items="statusItems"
              value-key="value"
              orientation="vertical"
            />
          </UFormField>
          <div class="rounded-xl border border-default bg-elevated/40 p-3 text-sm text-muted">
            <p class="font-medium text-toned">
              Нерепетиторские занятия не списываются
            </p>
            <p class="mt-1">
              Это правило действует всегда и не настраивается. Групповое занятие списывает 1 занятие с группового баланса целиком, независимо от посещаемости участников.
            </p>
          </div>
        </div>
      </UCard>
    </div>

    <div class="flex justify-end">
      <UButton
        label="Сохранить"
        icon="i-lucide-save"
        color="primary"
        :loading="saving"
        :disabled="loading"
        @click="save"
      />
    </div>
  </div>
</template>
