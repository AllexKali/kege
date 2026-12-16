import { ref, watch, type Ref } from 'vue'
import {
  readSortPreference,
  writeSortPreference,
  type SortPreference
} from '~/utils/presentationSort'

/**
 * Локальное предпочтение сортировки виджета: восстанавливается из
 * localStorage по постоянному/versioned-ключу и сохраняется при изменении.
 * Невалидные сохранённые значения заменяются default.
 */
export function useSortPreference<F extends string>(
  key: string,
  fields: readonly F[],
  fallback: SortPreference<F>
): Ref<SortPreference<F>> {
  const preference = ref<SortPreference<F>>(readSortPreference(key, fields, fallback))
  watch(preference, value => writeSortPreference(key, value), { deep: true })
  return preference as Ref<SortPreference<F>>
}
