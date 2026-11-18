import { describe, expect, it } from 'vitest'

import {
  DEFAULT_RETRY_POLICY,
  httpStatus,
  isAbortError,
  isRetryableError,
  parseRetryAfterMs,
  resolveRetryPolicy,
  retryAfterHeader,
  retryDelayMs,
  withRetry
} from '~/utils/httpRetry'

describe('resolveRetryPolicy', () => {
  it('по умолчанию повторяет только GET/HEAD', () => {
    expect(resolveRetryPolicy('GET')).toEqual(DEFAULT_RETRY_POLICY)
    expect(resolveRetryPolicy('head')).toEqual(DEFAULT_RETRY_POLICY)
    expect(resolveRetryPolicy('POST')).toBeNull()
    expect(resolveRetryPolicy('PUT')).toBeNull()
    expect(resolveRetryPolicy('PATCH')).toBeNull()
    expect(resolveRetryPolicy('DELETE')).toBeNull()
  })

  it('включает повтор для изменяющих запросов только явно', () => {
    expect(resolveRetryPolicy('POST', true)).toEqual(DEFAULT_RETRY_POLICY)
    expect(resolveRetryPolicy('PUT', { attempts: 5, baseDelayMs: 100 })).toEqual({
      attempts: 5,
      baseDelayMs: 100,
      maxDelayMs: DEFAULT_RETRY_POLICY.maxDelayMs
    })
  })

  it('умеет выключать повтор', () => {
    expect(resolveRetryPolicy('GET', false)).toBeNull()
  })

  it('ограничивает число попыток разумными пределами', () => {
    expect(resolveRetryPolicy('GET', { attempts: 100 })?.attempts).toBe(6)
    expect(resolveRetryPolicy('GET', { attempts: 0 })?.attempts).toBe(1)
  })
})

describe('httpStatus', () => {
  it('достаёт код из ответа и из statusCode', () => {
    expect(httpStatus({ response: { status: 503 } })).toBe(503)
    expect(httpStatus({ statusCode: 429 })).toBe(429)
    expect(httpStatus({ status: 401 })).toBe(401)
  })

  it('не путает сетевую ошибку с HTTP-ответом', () => {
    expect(httpStatus(new TypeError('Failed to fetch'))).toBeNull()
    expect(httpStatus(undefined)).toBeNull()
  })
})

describe('isRetryableError', () => {
  it('повторяет сетевые обрывы', () => {
    expect(isRetryableError(new TypeError('Failed to fetch'))).toBe(true)
    expect(isRetryableError({ name: 'FetchError', message: 'fetch failed' })).toBe(true)
  })

  it('повторяет временные ответы сервера', () => {
    for (const status of [408, 425, 429, 502, 503, 504]) {
      expect(isRetryableError({ statusCode: status })).toBe(true)
    }
  })

  it('не повторяет осмысленные ошибки клиента и 500', () => {
    for (const status of [400, 401, 403, 404, 409, 422, 500]) {
      expect(isRetryableError({ response: { status } })).toBe(false)
    }
  })

  it('не повторяет отменённые запросы', () => {
    expect(isRetryableError({ name: 'AbortError' })).toBe(false)
    expect(isAbortError({ cause: { name: 'AbortError' } })).toBe(true)
    expect(isAbortError({ code: 'ABORT_ERR' })).toBe(true)
  })

  it('повторяет NS_BINDING_ABORTED: Firefox отменяет запрос сам, а не пользователь', () => {
    expect(isAbortError({ message: 'NS_BINDING_ABORTED' })).toBe(false)
    expect(isRetryableError({ message: 'NS_BINDING_ABORTED' })).toBe(true)
    expect(isRetryableError({ cause: { message: 'NS_BINDING_ABORTED' } })).toBe(true)
    // Даже если Firefox завернул ошибку в AbortError, это всё равно сетевой сбой.
    expect(isRetryableError({ name: 'AbortError', message: 'NS_BINDING_ABORTED' })).toBe(true)
  })
})

describe('parseRetryAfterMs', () => {
  it('понимает секунды', () => {
    expect(parseRetryAfterMs('2')).toBe(2000)
    expect(parseRetryAfterMs('0')).toBe(0)
  })

  it('понимает HTTP-дату', () => {
    const now = Date.parse('2026-11-06T12:00:00Z')
    expect(parseRetryAfterMs('Fri, 06 Nov 2026 12:00:03 GMT', now)).toBe(3000)
  })

  it('игнорирует пустое и мусор', () => {
    expect(parseRetryAfterMs(null)).toBeNull()
    expect(parseRetryAfterMs('')).toBeNull()
    expect(parseRetryAfterMs('soon')).toBeNull()
  })
})

describe('retryAfterHeader', () => {
  it('читает заголовок из объекта Headers', () => {
    expect(retryAfterHeader({ response: { headers: new Headers({ 'Retry-After': '1' }) } })).toBe('1')
  })

  it('возвращает null, если ответа нет', () => {
    expect(retryAfterHeader(new TypeError('Failed to fetch'))).toBeNull()
  })
})

describe('withRetry', () => {
  const policy = { attempts: 3, baseDelayMs: 100, maxDelayMs: 1000 }

  function fakeSleep(delays: number[]) {
    return async (delayMs: number) => {
      delays.push(delayMs)
    }
  }

  it('возвращает результат со второй попытки после обрыва', async () => {
    const delays: number[] = []
    let calls = 0
    const result = await withRetry(
      async () => {
        calls += 1
        if (calls === 1) {
          throw new TypeError('Failed to fetch')
        }
        return 'ok'
      },
      policy,
      { sleep: fakeSleep(delays) }
    )
    expect(result).toBe('ok')
    expect(calls).toBe(2)
    expect(delays).toHaveLength(1)
    expect(delays[0]).toBeGreaterThanOrEqual(100)
  })

  it('повторяет 503 и учитывает Retry-After', async () => {
    const delays: number[] = []
    let calls = 0
    const result = await withRetry(
      async () => {
        calls += 1
        if (calls === 1) {
          throw {
            statusCode: 503,
            response: { status: 503, headers: new Headers({ 'Retry-After': '1' }) }
          }
        }
        return 'ok'
      },
      policy,
      { sleep: fakeSleep(delays) }
    )
    expect(result).toBe('ok')
    expect(calls).toBe(2)
    expect(delays[0]).toBeGreaterThanOrEqual(1000)
    expect(delays[0]).toBeLessThanOrEqual(1250)
  })

  it('не повторяет 400', async () => {
    let calls = 0
    await expect(withRetry(
      async () => {
        calls += 1
        throw { response: { status: 400 } }
      },
      policy,
      { sleep: async () => {} }
    )).rejects.toMatchObject({ response: { status: 400 } })
    expect(calls).toBe(1)
  })

  it('сдаётся после исчерпания попыток и отдаёт последнюю ошибку', async () => {
    let calls = 0
    const delays: number[] = []
    await expect(withRetry(
      async () => {
        calls += 1
        throw new Error(`network ${calls}`)
      },
      policy,
      { sleep: fakeSleep(delays) }
    )).rejects.toThrow('network 3')
    expect(calls).toBe(3)
    expect(delays).toHaveLength(2)
  })

  it('не повторяет отменённый запрос', async () => {
    let calls = 0
    await expect(withRetry(
      async () => {
        calls += 1
        throw { name: 'AbortError' }
      },
      policy,
      { sleep: async () => {} }
    )).rejects.toMatchObject({ name: 'AbortError' })
    expect(calls).toBe(1)
  })

  it('сообщает о каждом повторе через onRetry', async () => {
    const events: Array<{ attempt: number, delayMs: number }> = []
    let calls = 0
    const result = await withRetry(
      async () => {
        calls += 1
        if (calls < 3) {
          throw new TypeError('Failed to fetch')
        }
        return 'ok'
      },
      policy,
      {
        sleep: async () => {},
        onRetry: (_err, attempt, delayMs) => {
          events.push({ attempt, delayMs })
        }
      }
    )
    expect(result).toBe('ok')
    expect(events.map(event => event.attempt)).toEqual([1, 2])
  })
})

describe('retryDelayMs', () => {
  const policy = { attempts: 5, baseDelayMs: 100, maxDelayMs: 1000 }
  const noJitter = () => 0

  it('растёт экспоненциально и упирается в потолок', () => {
    expect(retryDelayMs(1, policy, null, noJitter)).toBe(100)
    expect(retryDelayMs(2, policy, null, noJitter)).toBe(200)
    expect(retryDelayMs(3, policy, null, noJitter)).toBe(400)
    expect(retryDelayMs(5, policy, null, noJitter)).toBe(1000)
    expect(retryDelayMs(10, policy, null, noJitter)).toBe(1000)
  })

  it('уважает Retry-After, но не выходит за потолок', () => {
    expect(retryDelayMs(1, policy, 500, noJitter)).toBe(500)
    expect(retryDelayMs(1, policy, 99_999, noJitter)).toBe(1000)
  })

  it('добавляет джиттер, не превышая потолок', () => {
    expect(retryDelayMs(1, policy, null, () => 1)).toBe(125)
    expect(retryDelayMs(1, policy, 1000, () => 1)).toBe(1000)
  })
})
