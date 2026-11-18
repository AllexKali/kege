import {
  KEEPALIVE_PATH,
  nextKeepaliveDelay,
  shouldSendKeepalive
} from '~/utils/connectionKeepalive'

/**
 * Пока страница открыта, раз в ~2 минуты шлём лёгкий GET на /nginx-health.
 *
 * Это не «лечит» NAT/фильтр, который рвёт простаивающие соединения, но не
 * даёт ему забыть mapping. В отличие от TCP keepalive, здесь идёт обычный
 * HTTP-запрос, поэтому его замечают и те middlebox'ы, которые считают
 * только прикладной трафик.
 *
 * Сигнал отправляется и из скрытой/свёрнутой вкладки: ученики часто
 * сворачивают браузер, чтобы работать в Python/Excel, и соединение не должно
 * умирать на это время. При возврате на вкладку сигнал отправляется сразу,
 * если с прошлого прошло больше интервала.
 *
 * В dev-режиме Nuxt сам отдаёт /nginx-health как 404, поэтому плагин выключен:
 * проверять его нужно на собранном фронтенде за nginx.
 */
export default defineNuxtPlugin(() => {
  if (import.meta.dev) {
    return
  }

  let lastSentAt: number | null = null
  let inFlight = false

  async function ping(): Promise<void> {
    // Если предыдущий сигнал ещё не завершился (например, сеть «зависла»),
    // не плодим параллельные запросы. Следующий тик попробует снова.
    if (inFlight) {
      return
    }
    inFlight = true
    lastSentAt = Date.now()

    try {
      // Намеренно без AbortController: при обрыве Firefox показывает
      // NS_BINDING_ABORTED именно на принудительно отменённый запрос.
      // Для health-check это только пугает в DevTools и ничего не лечит.
      await fetch(KEEPALIVE_PATH, {
        method: 'GET',
        cache: 'no-store',
        credentials: 'omit',
        headers: { 'X-Keepalive': '1' }
      })
    } catch {
      // Сигнал может не дойти, если сеть уже оборвалась. Это не ошибка
      // пользователя: обычные запросы и их retry покажут проблему сами.
    } finally {
      inFlight = false
    }
  }

  function pingIfStale(): void {
    if (shouldSendKeepalive(Date.now(), lastSentAt)) {
      void ping()
    }
  }

  function scheduleNext(): void {
    setTimeout(() => {
      pingIfStale()
      scheduleNext()
    }, nextKeepaliveDelay())
  }

  // Возврат на вкладку/окно, восстановление после bfcache или сети — хороший
  // момент, чтобы сразу обновить соединение, не дожидаясь очередного тика.
  document.addEventListener('visibilitychange', pingIfStale)
  window.addEventListener('focus', pingIfStale)
  window.addEventListener('pageshow', pingIfStale)
  window.addEventListener('online', pingIfStale)

  scheduleNext()
})
