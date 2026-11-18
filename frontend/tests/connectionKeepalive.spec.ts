import { describe, expect, it } from 'vitest'

import {
  KEEPALIVE_INTERVAL_MS,
  nextKeepaliveDelay,
  shouldSendKeepalive
} from '~/utils/connectionKeepalive'

describe('nextKeepaliveDelay', () => {
  it('держит задержку в коридоре interval ± jitter', () => {
    expect(nextKeepaliveDelay(120_000, 20_000, () => 0)).toBe(100_000)
    expect(nextKeepaliveDelay(120_000, 20_000, () => 0.5)).toBe(120_000)
    expect(nextKeepaliveDelay(120_000, 20_000, () => 1)).toBe(140_000)
  })

  it('не позволяет выставить слишком маленький интервал', () => {
    expect(nextKeepaliveDelay(10_000, 20_000, () => 0)).toBe(30_000)
  })
})

describe('shouldSendKeepalive', () => {
  it('шлёт первый сигнал и затем не чаще интервала', () => {
    expect(shouldSendKeepalive(1_000, null)).toBe(true)
    expect(shouldSendKeepalive(KEEPALIVE_INTERVAL_MS - 1, 0)).toBe(false)
    expect(shouldSendKeepalive(KEEPALIVE_INTERVAL_MS, 0)).toBe(true)
  })

  it('не зависит от видимости вкладки: скрытая вкладка тоже продлевает сессию', () => {
    // Функция вообще не принимает visibilityState — это регрессионный тест
    // на то, что мы снова не начнём пропускать сигналы в свёрнутом браузере.
    expect(shouldSendKeepalive(120_000, null)).toBe(true)
    expect(shouldSendKeepalive(240_000, 120_000)).toBe(true)
  })
})
