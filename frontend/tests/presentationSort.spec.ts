import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { beforeEach, describe, expect, it } from 'vitest'
import {
  compareSortValues,
  parseSortOption,
  readSortPreference,
  readStringPreference,
  sortByPreference,
  sortOptionValue,
  stableSorted,
  writeSortPreference,
  writeStringPreference
} from '../app/utils/presentationSort'
import { resolveAnalyticsTab, isVariantOverviewTab } from '../app/utils/analyticsOverview'

describe('compareSortValues', () => {
  it('отсутствующие значения всегда в конце независимо от направления', () => {
    expect(compareSortValues(null, 1, 'asc')).toBeGreaterThan(0)
    expect(compareSortValues(null, 1, 'desc')).toBeGreaterThan(0)
    expect(compareSortValues(1, undefined, 'desc')).toBeLessThan(0)
    expect(compareSortValues(null, null, 'asc')).toBe(0)
    expect(compareSortValues(Number.NaN, 0, 'asc')).toBeGreaterThan(0)
  })

  it('числа сравниваются численно, строки — по-русски', () => {
    expect(compareSortValues(2, 10, 'asc')).toBeLessThan(0)
    expect(compareSortValues(2, 10, 'desc')).toBeGreaterThan(0)
    expect(compareSortValues('Анна', 'Борис', 'asc')).toBeLessThan(0)
    expect(compareSortValues('Анна', 'Борис', 'desc')).toBeGreaterThan(0)
  })
})

describe('stableSorted и sortByPreference', () => {
  it('равные значения сохраняют естественный порядок', () => {
    const items = [
      { id: 'a', value: 1 },
      { id: 'b', value: 1 },
      { id: 'c', value: 0 },
      { id: 'd', value: 1 }
    ]
    const sorted = stableSorted(items, (x, y) => x.value - y.value)
    expect(sorted.map(item => item.id)).toEqual(['c', 'a', 'b', 'd'])
  })

  it('sortByPreference не меняет исходный массив и ставит пустые в конец', () => {
    const items = [
      { id: 'a', value: null as number | null },
      { id: 'b', value: 5 },
      { id: 'c', value: 3 }
    ]
    const sorted = sortByPreference(items, { field: 'value', direction: 'desc' }, {
      value: item => item.value
    })
    expect(sorted.map(item => item.id)).toEqual(['b', 'c', 'a'])
    expect(items.map(item => item.id)).toEqual(['a', 'b', 'c'])
  })
})

describe('localStorage предпочтения сортировки', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('сохраняет и восстанавливает валидное предпочтение', () => {
    writeSortPreference('analytics:v1:test', { field: 'score', direction: 'desc' })
    expect(readSortPreference('analytics:v1:test', ['score', 'name'], { field: 'name', direction: 'asc' }))
      .toEqual({ field: 'score', direction: 'desc' })
  })

  it('неизвестное поле или направление возвращается к default', () => {
    localStorage.setItem('analytics:v1:test', JSON.stringify({ field: 'unknown', direction: 'asc' }))
    expect(readSortPreference('analytics:v1:test', ['score'], { field: 'score', direction: 'asc' }))
      .toEqual({ field: 'score', direction: 'asc' })
    localStorage.setItem('analytics:v1:test', 'не-json')
    expect(readSortPreference('analytics:v1:test', ['score'], { field: 'score', direction: 'asc' }))
      .toEqual({ field: 'score', direction: 'asc' })
  })

  it('строковое предпочтение проверяется по белому списку', () => {
    writeStringPreference('analytics:v1:str', 'number')
    expect(readStringPreference('analytics:v1:str', ['delta', 'number'], 'delta')).toBe('number')
    writeStringPreference('analytics:v1:str', 'bogus')
    expect(readStringPreference('analytics:v1:str', ['delta', 'number'], 'delta')).toBe('delta')
  })

  it('значение контрола round-trip через parseSortOption', () => {
    const pref = { field: 'raw_score_percent' as const, direction: 'desc' as const }
    expect(sortOptionValue(pref)).toBe('raw_score_percent:desc')
    expect(parseSortOption('raw_score_percent:desc', ['number', 'raw_score_percent'], { field: 'number', direction: 'asc' }))
      .toEqual(pref)
    expect(parseSortOption('bogus', ['number'], { field: 'number', direction: 'asc' }))
      .toEqual({ field: 'number', direction: 'asc' })
  })
})

describe('страница ученика: независимые сортировки графиков заданий', () => {
  it('графики баллов и статусов используют разные ключи, refs и options', () => {
    const source = readFileSync(
      resolve(process.cwd(), 'app/pages/dashboard/students/[id].vue'),
      'utf8'
    )
    expect(source).toContain('\'analytics:v1:student:task-score-chart\'')
    expect(source).toContain('\'analytics:v1:student:task-status-chart\'')
    expect(source).not.toContain('studentTasksSort')
    expect(source).toContain('setStudentTaskScoreSort')
    expect(source).toContain('setStudentTaskStatusSort')
    expect(source).toContain('sortedFilteredTasksByStatus')
  })
})

describe('resolveAnalyticsTab (новые вкладки)', () => {
  it('legacy variant маппится в overview, tasks сохраняется', () => {
    expect(resolveAnalyticsTab({ tab: 'variant' })).toBe('overview')
    expect(resolveAnalyticsTab({ tab: 'tasks' })).toBe('tasks')
    expect(isVariantOverviewTab('overview')).toBe(true)
    expect(isVariantOverviewTab('tasks')).toBe(true)
    expect(isVariantOverviewTab('students')).toBe(false)
    expect(isVariantOverviewTab('dynamics')).toBe(false)
  })
})
