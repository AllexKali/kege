import { h } from 'vue'
import { UButton } from '#components'

/** Минимум методов TanStack-колонки, нужных для сортировки. */
interface SortableColumn {
  getIsSorted: () => false | 'asc' | 'desc'
  toggleSorting: (desc?: boolean) => void
}

/**
 * Заголовок сортируемой колонки для `UTable`.
 *
 * Nuxt UI сам не отрисовывает кнопку сортировки: заголовок нужно задать
 * функцией, которая рисует кнопку со стрелкой направления и переключает
 * сортировку колонки по клику.
 */
export function sortableHeader(label: string) {
  return ({ column }: { column: SortableColumn }) => {
    const sorted = column.getIsSorted()
    return h(UButton, {
      color: 'neutral',
      variant: 'ghost',
      size: 'sm',
      class: '-mx-2.5',
      label,
      trailingIcon: sorted === 'asc'
        ? 'i-lucide-arrow-up-narrow-wide'
        : sorted === 'desc'
          ? 'i-lucide-arrow-down-wide-narrow'
          : 'i-lucide-arrow-up-down',
      onClick: () => column.toggleSorting(sorted === 'asc')
    })
  }
}
