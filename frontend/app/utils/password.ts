import type { PasswordPolicy } from '~/types/api'

const DIGITS = '23456789'
const LOWER = 'abcdefghijkmnpqrstuvwxyz'
const UPPER = 'ABCDEFGHJKLMNPQRSTUVWXYZ'
const SYMBOLS = '!@#$%^&*-_=+?'

/** Безопасное случайное целое в диапазоне [0, max). */
function randomInt(max: number): number {
  const cryptoObj = globalThis.crypto
  if (cryptoObj?.getRandomValues) {
    const arr = new Uint32Array(1)
    cryptoObj.getRandomValues(arr)
    return (arr[0] ?? 0) % max
  }
  return Math.floor(Math.random() * max)
}

/** Случайный символ строки. */
function pick(source: string): string {
  return source.charAt(randomInt(source.length))
}

/**
 * Генерирует пароль на клиенте по тем же критериям, что и backend
 * (используется при сбросе пароля, где сервер не генерирует его сам).
 */
export function generatePassword(policy: PasswordPolicy): string {
  const pools: string[] = []
  if (policy.digits) {
    pools.push(DIGITS)
  }
  if (policy.lowercase) {
    pools.push(LOWER)
  }
  if (policy.uppercase) {
    pools.push(UPPER)
  }
  if (policy.symbols) {
    pools.push(SYMBOLS)
  }
  if (!pools.length) {
    pools.push(LOWER)
  }

  const all = pools.join('')
  const length = Math.max(policy.length, pools.length, 6)
  const chars: string[] = pools.map(pool => pick(pool))

  while (chars.length < length) {
    chars.push(pick(all))
  }

  // Перемешивание Фишера–Йетса
  for (let i = chars.length - 1; i > 0; i--) {
    const j = randomInt(i + 1)
    const current = chars[i]
    const target = chars[j]
    if (current !== undefined && target !== undefined) {
      chars[i] = target
      chars[j] = current
    }
  }

  return chars.slice(0, length).join('')
}
