/**
 * Копирование текста в буфер обмена с уведомлением.
 * (Отдельное имя от vueuse `useClipboard`, чтобы не конфликтовать при автоимпорте.)
 */
export function useCopyToClipboard() {
  const toast = useToast()

  async function copy(value: string, title = 'Скопировано') {
    if (!import.meta.client) {
      return
    }
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(value)
      } else {
        copyFallback(value)
      }
      toast.add({ title, icon: 'i-lucide-clipboard-check', color: 'success' })
    } catch {
      toast.add({
        title: 'Не удалось скопировать',
        description: 'Скопируйте значение вручную',
        color: 'error'
      })
    }
  }

  return { copy }
}

/** Фолбэк для окружений без Clipboard API. */
function copyFallback(value: string) {
  const el = document.createElement('textarea')
  el.value = value
  el.setAttribute('readonly', '')
  el.style.position = 'fixed'
  el.style.opacity = '0'
  document.body.appendChild(el)
  el.select()
  document.execCommand('copy')
  document.body.removeChild(el)
}
