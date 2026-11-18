/**
 * Параметры «я ещё здесь»-сигнала открытой страницы.
 *
 * Зачем: между браузером и nginx может стоять NAT/фильтр с idle-таймаутом
 * около 5 минут. TCP keepalive от nginx не всегда обновляет такой таймер,
 * а браузер после простоя пытается отправить запрос в уже мёртвый сокет и
 * получает ERR_CONNECTION_RESET / NS_BINDING_ABORTED. Дешёвый GET раз в
 * 2 минуты держит соединение (и NAT mapping) живым.
 *
 * Важно: сигнал шлётся и из свёрнутой/скрытой вкладки. Ученики часто
 * сворачивают браузер, чтобы решать задачи в Python или Excel, и именно
 * в это время соединение простаивает дольше всего.
 *
 * Логика вынесена из плагина, чтобы её можно было покрыть unit-тестами.
 */

/** Endpoint nginx, который отвечает быстро и не трогает приложение. */
export const KEEPALIVE_PATH = '/nginx-health'

/** Базовая периодичность: 2 минуты — с запасом до типичного idle-таймаута в 5 минут. */
export const KEEPALIVE_INTERVAL_MS = 120_000

/** Разброс, чтобы 30 учеников не слали сигнал одновременно. */
export const KEEPALIVE_JITTER_MS = 20_000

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
 * Пора ли отправить очередной сигнал. Видимость вкладки намеренно не
 * учитывается: скрытая/свёрнутая вкладка тоже должна поддерживать соединение.
 */
export function shouldSendKeepalive(
  now: number,
  lastSentAt: number | null,
  intervalMs: number = KEEPALIVE_INTERVAL_MS
): boolean {
  if (lastSentAt === null) return true
  return now - lastSentAt >= intervalMs
}
