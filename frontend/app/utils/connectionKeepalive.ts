/**
 * Параметры «я ещё здесь»-сигнала открытой страницы.
 *
 * Зачем: между браузером и nginx может стоять NAT/фильтр с idle-таймаутом
 * около 5 минут. TCP keepalive от nginx не всегда обновляет такой таймер,
 * а браузер после простоя пытается отправить запрос в уже мёртвый сокет и
 * получает ERR_CONNECTION_RESET. Дешёвый GET раз в 2–3 минуты держит
 * соединение (и NAT mapping) живым.
 *
 * Логика вынесена из плагина, чтобы её можно было покрыть unit-тестами.
 */

/** Endpoint nginx, который отвечает быстро и не трогает приложение. */
export const KEEPALIVE_PATH = '/nginx-health'

/** Базовая периодичность: 2,5 минуты — меньше типичного idle-таймаута в 5 минут. */
export const KEEPALIVE_INTERVAL_MS = 150_000

/** Разброс, чтобы 30 учеников не слали сигнал одновременно. */
export const KEEPALIVE_JITTER_MS = 30_000

/** Если ответа нет, не ждём дольше 10 секунд. */
export const KEEPALIVE_TIMEOUT_MS = 10_000

/**
 * Следующая задержка с джиттером. Диапазон: [interval - jitter, interval + jitter].
 */
export function nextKeepaliveDelay(
  intervalMs: number = KEEPALIVE_INTERVAL_MS,
  jitterMs: number = KEEPALIVE_JITTER_MS,
  random: () => number = Math.random
): number {
  const spread = Math.max(0, jitterMs)
  const offset = Math.round(random() * spread * 2 - spread)
  return Math.max(30_000, intervalMs + offset)
}

/**
 * Сигнал нужен только для видимой вкладки. При возврате на вкладку шлём его
 * внеочередно, если с прошлого прошло больше интервала.
 */
export function shouldSendKeepalive(
  visibility: DocumentVisibilityState,
  now: number,
  lastSentAt: number | null,
  intervalMs: number = KEEPALIVE_INTERVAL_MS
): boolean {
  if (visibility !== 'visible') return false
  if (lastSentAt === null) return true
  return now - lastSentAt >= intervalMs
}
