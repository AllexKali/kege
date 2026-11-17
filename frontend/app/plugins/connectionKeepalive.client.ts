import {
  KEEPALIVE_PATH,
  KEEPALIVE_TIMEOUT_MS,
  nextKeepaliveDelay,
  shouldSendKeepalive
} from '~/utils/connectionKeepalive'

/**
 * Пока страница открыта, раз в 2–3 минуты шлём лёгкий GET на /nginx-health.
 *
 * Это не «лечит» NAT/фильтр, который рвёт простаивающие соединения, но не
 * даёт ему забыть mapping. В отличие от TCP keepalive, здесь идёт обычный
 * HTTP-запрос, поэтому его замечают и те middlebox'ы, которые считают
 * только прикладной трафик.
 *
 * В dev-режиме Nuxt сам отдаёт /nginx-health как 404, поэтому плагин выключен:
 * проверять его нужно на собранном фронтенде за nginx.
 */
export default defineNuxtPlugin(() => {
  if (import.meta.dev) {
    return
  }

  let lastSentAt: number | null = null

  async function ping(): Promise<void> {
    lastSentAt = Date.now()
    const controller = new AbortController()
    const timeout = setTimeout(() => controller.abort(), KEEPALIVE_TIMEOUT_MS)

    try {
      await fetch(KEEPALIVE_PATH, {
        method: 'GET',
        cache: 'no-store',
        credentials: 'omit',
        headers: { 'X-Keepalive': '1' },
        signal: controller.signal
      })
    } catch {
      // Сигнал может не дойти, если сеть уже оборвалась. Это не ошибка
      // пользователя: обычные запросы и их retry покажут проблему сами.
    } finally {
      clearTimeout(timeout)
    }
  }

  function scheduleNext(): void {
    setTimeout(() => {
      if (shouldSendKeepalive(document.visibilityState, Date.now(), lastSentAt)) {
        void ping()
      }
      scheduleNext()
    }, nextKeepaliveDelay())
  }

  function onVisibilityChange(): void {
    if (shouldSendKeepalive(document.visibilityState, Date.now(), lastSentAt)) {
      void ping()
    }
  }

  document.addEventListener('visibilitychange', onVisibilityChange)
  scheduleNext()
})
