<script setup lang="ts">
import type { GroupResponse, TutorPackage, TutorPayment, TutorTargetKind } from '~/types/api'

import { useTutorApi } from '~/composables/useTutorApi'
import { formatLocalDate } from '~/utils/datetime'
import { isTutorPaymentExpired, tutorMoney, tutorValidUntilFromPackage } from '~/utils/tutor'

/** Оплата/абонемент: пакет подставляет значения, но их можно переопределить. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  payment?: TutorPayment | null
  students: { id: string, username: string }[]
  groups: GroupResponse[]
  packages: TutorPackage[]
  initialStudentId?: string
  initialGroupId?: number | null
}>()

const emit = defineEmits<{ saved: [] }>()

const api = useTutorApi()
const toast = useToast()

const form = reactive({
  paidAt: formatLocalDate(new Date()),
  targetKind: 'student' as TutorTargetKind,
  studentId: '' as string,
  groupId: undefined as number | undefined,
  packageId: undefined as string | undefined,
  lessonsCount: 1 as number | null,
  amount: null as number | null,
  validUntil: '',
  comment: ''
})

const saving = ref(false)
const formError = ref('')
let initializing = false

const isEdit = computed(() => Boolean(props.payment?.id))
const isExpired = computed(() => isTutorPaymentExpired(form.validUntil))
const selectedPackage = computed(
  () => props.packages.find(pkg => pkg.id === form.packageId) ?? null
)

const activePackages = computed(() => props.packages.filter(pkg =>
  pkg.is_active
  && pkg.balance_type === (form.targetKind === 'group' ? 'group' : 'individual')
))
const packageOptions = computed(() => activePackages.value.map(pkg => ({
  label: `${pkg.name} · ${pkg.lessons_count} ${pkg.balance_type === 'group' ? 'занятий (группа)' : 'занятий'} · ${tutorMoney(pkg.package_price)}`,
  value: pkg.id
})))
const studentOptions = computed(() => props.students.map(student => ({
  label: student.username,
  value: student.id
})))
const groupOptions = computed(() => props.groups.map(group => ({
  label: group.name,
  value: group.id
})))

/** В редактировании показываем пакет, даже если он уже деактивирован. */
const selectedPackageLabel = computed(() => {
  const pkg = selectedPackage.value
  if (pkg) return pkg.name
  return props.payment?.package_name ?? null
})

function applyPackage(pkg: TutorPackage | null) {
  if (!pkg) return
  form.lessonsCount = pkg.lessons_count
  form.amount = pkg.package_price
  form.validUntil = tutorValidUntilFromPackage(form.paidAt, pkg) ?? ''
}

function resetForm() {
  initializing = true
  const payment = props.payment
  form.paidAt = payment?.paid_at?.slice(0, 10) || formatLocalDate(new Date())
  form.targetKind = payment
    ? (payment.group_id != null ? 'group' : 'student')
    : (
        props.initialGroupId != null ? 'group' : props.initialStudentId ? 'student' : 'student'
      )
  form.studentId = payment?.student_id ?? props.initialStudentId ?? ''
  form.groupId = payment?.group_id ?? props.initialGroupId ?? undefined
  form.packageId = payment?.package_id ?? undefined
  form.lessonsCount = payment?.lessons_count ?? 1
  form.amount = payment?.amount ?? null
  form.validUntil = payment?.valid_until?.slice(0, 10) ?? ''
  form.comment = payment?.comment ?? ''
  formError.value = ''
  initializing = false
}

watch(open, (value) => {
  if (value) resetForm()
})

watch(() => form.packageId, (value) => {
  if (initializing) return
  if (value == null) return
  applyPackage(props.packages.find(pkg => pkg.id === value) ?? null)
})

watch(() => form.targetKind, () => {
  if (initializing) return
  if (selectedPackage.value && selectedPackage.value.balance_type !== (form.targetKind === 'group' ? 'group' : 'individual')) {
    form.packageId = undefined
  }
})

watch(() => form.paidAt, () => {
  if (!initializing && selectedPackage.value) {
    applyPackage(selectedPackage.value)
  }
})

async function save() {
  formError.value = ''
  if (form.targetKind === 'group' && form.groupId == null) {
    formError.value = 'Выберите группу'
    return
  }
  if (form.targetKind === 'student' && !form.studentId) {
    formError.value = 'Выберите ученика'
    return
  }
  if (!form.paidAt) {
    formError.value = 'Укажите дату оплаты'
    return
  }
  if (!form.lessonsCount || form.lessonsCount <= 0) {
    formError.value = 'Число оплаченных занятий должно быть больше нуля'
    return
  }
  saving.value = true
  try {
    const body = {
      paid_at: form.paidAt,
      student_id: form.targetKind === 'student' ? form.studentId : null,
      group_id: form.targetKind === 'group' ? (form.groupId ?? null) : null,
      package_id: form.packageId ?? null,
      lessons_count: form.lessonsCount,
      amount: form.amount,
      valid_until: form.validUntil || null,
      comment: form.comment.trim() || null
    }
    if (isEdit.value && props.payment) {
      await api.updatePayment(props.payment.id, body)
    } else {
      await api.createPayment(body)
    }
    toast.add({ title: 'Оплата сохранена. Остаток пересчитан', color: 'success' })
    open.value = false
    emit('saved')
  } catch (err) {
    formError.value = apiErrorMessage(err, 'Не удалось сохранить оплату')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <UModal
    v-model:open="open"
    :title="isEdit ? 'Изменить оплату' : 'Добавить оплату'"
    description="Пустой срок действия означает бессрочную оплату."
    :ui="{ content: 'sm:max-w-2xl' }"
  >
    <template #body>
      <UForm
        id="tutor-payment-form"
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
        <UAlert
          v-if="isExpired"
          color="warning"
          variant="subtle"
          icon="i-lucide-triangle-alert"
          title="Срок оплаты истёк"
          description="Остаток рассчитывается по настройке преподавателя."
        />

        <div class="grid gap-3 sm:grid-cols-2">
          <UFormField
            label="Дата оплаты"
            required
          >
            <UInput
              v-model="form.paidAt"
              type="date"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Пакет"
            hint="необязательно"
          >
            <USelectMenu
              v-model="form.packageId"
              :items="packageOptions"
              value-key="value"
              clear
              :placeholder="selectedPackageLabel ? `Сейчас: ${selectedPackageLabel}` : 'Вручную'"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField label="Цель">
          <div class="flex gap-2">
            <UButton
              label="Ученик"
              icon="i-lucide-user-round"
              :color="form.targetKind === 'student' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'student' ? 'solid' : 'outline'"
              @click="form.targetKind = 'student'"
            />
            <UButton
              label="Группа"
              icon="i-lucide-users-round"
              :color="form.targetKind === 'group' ? 'primary' : 'neutral'"
              :variant="form.targetKind === 'group' ? 'solid' : 'outline'"
              @click="form.targetKind = 'group'"
            />
          </div>
        </UFormField>

        <UFormField
          :label="form.targetKind === 'group' ? 'Группа' : 'Ученик'"
          required
        >
          <USelectMenu
            v-if="form.targetKind === 'group'"
            v-model="form.groupId"
            :items="groupOptions"
            value-key="value"
            placeholder="Выберите группу"
            class="w-full"
          />
          <USelectMenu
            v-else
            v-model="form.studentId"
            :items="studentOptions"
            value-key="value"
            placeholder="Выберите ученика"
            class="w-full"
          />
        </UFormField>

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
          <UFormField label="Сумма, ₽">
            <UInput
              v-model.number="form.amount"
              type="number"
              min="0"
              class="w-full"
            />
          </UFormField>
          <UFormField
            label="Действует до"
            hint="пусто — бессрочно"
          >
            <UInput
              v-model="form.validUntil"
              type="date"
              class="w-full"
            />
          </UFormField>
        </div>

        <UFormField label="Комментарий">
          <UTextarea
            v-model="form.comment"
            :rows="2"
            class="w-full"
          />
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
          form="tutor-payment-form"
          :loading="saving"
        />
      </div>
    </template>
  </UModal>
</template>
