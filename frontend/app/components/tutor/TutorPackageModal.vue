<script setup lang="ts">
import type { TutorBalanceType, TutorPackage, TutorValidityType } from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'

/** Шаблон абонемента: значения копируются в оплату при выборе пакета. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{ packageItem?: TutorPackage | null }>()
const emit = defineEmits<{ saved: [] }>()

const api = useTutorApi()
const toast = useToast()

const typeOptions: { label: string, value: TutorBalanceType }[] = [
  { label: 'Индивидуальный', value: 'individual' },
  { label: 'Групповой', value: 'group' }
]
const validityOptions: { label: string, value: TutorValidityType }[] = [
  { label: 'Бессрочно', value: 'unlimited' },
  { label: 'Дни', value: 'days' },
  { label: 'Месяцы', value: 'months' }
]

const form = reactive({
  name: '',
  balanceType: 'individual' as TutorBalanceType,
  lessonsCount: 1 as number | null,
  packagePrice: null as number | null,
  participantPrice: null as number | null,
  durationMinutes: null as number | null,
  validityType: 'unlimited' as TutorValidityType,
  validityValue: null as number | null,
  isActive: true
})

const saving = ref(false)
const formError = ref('')
const isEdit = computed(() => Boolean(props.packageItem?.id))

watch(open, (value) => {
  if (!value) return
  const pkg = props.packageItem
  form.name = pkg?.name ?? ''
  form.balanceType = pkg?.balance_type ?? 'individual'
  form.lessonsCount = pkg?.lessons_count ?? 1
  form.packagePrice = pkg?.package_price ?? null
  form.participantPrice = pkg?.participant_price ?? null
  form.durationMinutes = pkg?.duration_minutes ?? null
  form.validityType = pkg?.validity_type ?? 'unlimited'
  form.validityValue = pkg?.validity_value ?? null
  form.isActive = pkg?.is_active ?? true
  formError.value = ''
})

watch(() => form.validityType, (value) => {
  if (value === 'unlimited') {
    form.validityValue = null
  }
})

async function save() {
  formError.value = ''
  if (!form.name.trim()) {
    formError.value = 'Укажите название пакета'
    return
  }
  if (!form.lessonsCount || form.lessonsCount <= 0) {
    formError.value = 'Число занятий должно быть больше нуля'
    return
  }
  if (form.validityType !== 'unlimited' && (!form.validityValue || form.validityValue <= 0)) {
    formError.value = 'Укажите срок действия пакета'
    return
  }
  saving.value = true
  try {
    const body = {
      name: form.name.trim(),
      balance_type: form.balanceType,
      lessons_count: form.lessonsCount,
      package_price: form.packagePrice,
      participant_price: form.balanceType === 'group' ? form.participantPrice : null,
      duration_minutes: form.durationMinutes,
      validity_type: form.validityType,
      validity_value: form.validityType === 'unlimited' ? null : form.validityValue,
      is_active: form.isActive
    }
    if (isEdit.value && props.packageItem) {
      await api.updatePackage(props.packageItem.id, body)
    } else {
      await api.createPackage(body)
    }
    toast.add({ title: 'Пакет сохранён', color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    formError.value = apiErrorMessage(err, 'Не удалось сохранить пакет')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Изменить пакет' : 'Создать пакет'"
    description="Пакет — шаблон абонемента. В конкретной оплате его значения можно переопределить."
    :ui="{ content: 'sm:max-w-2xl' }"
  >
    <template #body>
      <UForm
        id="tutor-package-form"
        :state="form"
        class="space-y-4"
        @submit.prevent="save"
      >
        <UAlert
          v-if="formError"
          color="error"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          :description="formError"
        />

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField
            label="Название"
            required
          >
            <UInput
              v-model="form.name"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Тип"
            required
          >
            <USelect
              v-model="form.balanceType"
              :items="typeOptions"
              class="w-full"
            />
          </UFormField>
        </div>

        <div class="grid gap-3 sm:grid-cols-3">
          <UFormField
            label="Занятий"
            required
          >
            <UInput
              v-model.number="form.lessonsCount"
              type="number"
              min="1"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Цена пакета, ₽">
            <UInput
              v-model.number="form.packagePrice"
              type="number"
              min="0"
              class="w-full"
            />
          </UFormField>
          <UFormField
            v-if="form.balanceType === 'group'"
            label="Цена за участника, ₽"
          >
            <UInput
              v-model.number="form.participantPrice"
              type="number"
              min="0"
              class="w-full"
            />
          </UFormField>
          <UFormField label="Длительность занятия, мин">
            <UInput
              v-model.number="form.durationMinutes"
              type="number"
              min="1"
              class="w-full"
            />
          </UFormField>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField label="Срок действия">
            <USelect
              v-model="form.validityType"
              :items="validityOptions"
              class="w-full"
            />
          </UFormField>
          <UFormField
            v-if="form.validityType !== 'unlimited'"
            label="Срок, дней/месяцев"
            required
          >
            <UInput
              v-model.number="form.validityValue"
              type="number"
              min="1"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField label="Активен">
          <USwitch v-model="form.isActive" />
        </UFormField>
      </UForm>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          label="Сохранить"
          icon="i-lucide-check"
          color="primary"
          type="submit"
          form="tutor-package-form"
          :loading="saving"
        />
      </div>
    </template>
  </UModal>
</template>
