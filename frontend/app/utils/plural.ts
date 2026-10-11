/**
 * Русское склонение существительного в зависимости от числа.
 * plural(1, 'ученик', 'ученика', 'учеников') → 'ученик'
 */
export function plural(count: number, one: string, few: string, many: string): string {
  const abs = Math.abs(count) % 100
  const last = abs % 10
  if (abs > 10 && abs < 20) {
    return many
  }
  if (last > 1 && last < 5) {
    return few
  }
  if (last === 1) {
    return one
  }
  return many
}
