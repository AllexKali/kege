<script setup lang="ts">
/** Подтверждение удаления записи кабинета с явным указанием последствия. */
const open = defineModel<boolean>('open', { default: false })

const props = defineProps<{
  title: string
  description?: string
  confirmLabel?: string
  loading?: boolean
}>()

const emit = defineEmits<{ confirm: [] }>()
</script>

<template>
  <UModal
    v-model:open="open"
    :title="props.title"
    :description="props.description"
    :ui="{ content: 'sm:max-w-md' }"
  >
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton
          label="Отмена"
          color="neutral"
          variant="ghost"
          @click="open = false"
        />
        <UButton
          :label="props.confirmLabel ?? 'Удалить'"
          icon="i-lucide-trash-2"
          color="error"
          :loading="props.loading"
          @click="emit('confirm')"
        />
      </div>
    </template>
  </UModal>
</template>
