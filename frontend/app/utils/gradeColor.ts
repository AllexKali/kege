/**
 * Цвет оценки по позиции значения в шкале `min..max`:
 * минимум — красный, середина — жёлтый, максимум — зелёный.
 */

const RED: [number, number, number] = [0xef, 0x44, 0x44]
const YELLOW: [number, number, number] = [0xea, 0xb3, 0x08]
const GREEN: [number, number, number] = [0x22, 0xc5, 0x5e]

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value))
}

function mix(
  from: [number, number, number],
  to: [number, number, number],
  ratio: number
): [number, number, number] {
  const t = clamp(ratio, 0, 1)
  return [
    Math.round(from[0] + (to[0] - from[0]) * t),
    Math.round(from[1] + (to[1] - from[1]) * t),
    Math.round(from[2] + (to[2] - from[2]) * t)
  ]
}

function toHex([r, g, b]: [number, number, number]): string {
  return `#${[r, g, b].map(channel => channel.toString(16).padStart(2, '0')).join('')}`
}

export function gradeColor(
  value: number | null | undefined,
  min: number,
  max: number
): string | undefined {
  if (value == null || Number.isNaN(value)) {
    return undefined
  }
  const low = Math.min(min, max)
  const high = Math.max(min, max)
  if (!Number.isFinite(low) || !Number.isFinite(high)) {
    return undefined
  }
  if (low === high) {
    return toHex(YELLOW)
  }
  const t = clamp((value - low) / (high - low), 0, 1)
  if (t <= 0.5) {
    return toHex(mix(RED, YELLOW, t * 2))
  }
  return toHex(mix(YELLOW, GREEN, (t - 0.5) * 2))
}
