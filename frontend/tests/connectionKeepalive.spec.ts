import { describe, expect, it } from 'vitest'

import {
  KEEPALIVE_INTERVAL_MS,
  nextKeepaliveDelay,
  shouldSendKeepalive
} from '~/utils/connectionKeepalive'

describe('nextKeepaliveDelay', () => {
  it('держит задержку в коридоре interval ± jitter', () => {
    expect(nextKeepaliveDelay(150_000, 30_000, () => 0)).toBe(120_000)
    expect(nextKeepaliveDelay(150_000, 30_000, () => 0.5)).toBe(150_000)
    expect(nextKeepaliveDelay(150_000, 30_000, () => 1)).toBe(180_000)
  })

  it('не позволяет выставить слишком маленький интервал', () => {
    expect(nextKeepaliveDelay(10_000, 30_000, () => 0)).toBe(30_000)
  })
})

describe('shouldSendKeepalive', () => {
  it('не шлёт сигнал из скрытой вкладки', () => {
    expect(shouldSendKeepalive('hidden', 1_000_000, null)).toBe(false)
    expect(shouldSendKeepalive('hidden', 1_000_000, 0)).toBe(false)
  })

  it('шлёт первый сигнал и затем не чаще интервала', () => {
    expect(shouldSendKeepalive('visible', 1_000, null)).toBe(true)
    expect(shouldSendKeepalive('visible', KEEPALIVE_INTERVAL_MS - 1, 0)).toBe(false)
    expect(shouldSendKeepalive('visible', KEEPALIVE_INTERVAL_MS, 0)).toBe(true)
  })
})
