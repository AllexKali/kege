import { describe, expect, it } from 'vitest'
import {
  ANSWER_TYPES,
  defaultAnswerSpec,
  defaultScoringConfig,
  isAutoGraded,
  needsKey,
  validateAnswerSpec,
  validateScoringConfig,
  validateTaskSpec
} from '../app/utils/taskSpec'

describe('needsKey / isAutoGraded', () => {
  it('key required for auto-graded types only', () => {
    expect(needsKey('matching')).toBe(true)
    expect(needsKey('multi_select')).toBe(true)
    expect(needsKey('short_text')).toBe(false)
    expect(needsKey('extended')).toBe(false)
  })
  it('extended is manual review', () => {
    expect(isAutoGraded('extended')).toBe(false)
    expect(isAutoGraded('matching')).toBe(true)
  })
  it('all answer types have labels', () => {
    expect(ANSWER_TYPES.length).toBeGreaterThanOrEqual(8)
    for (const item of ANSWER_TYPES) {
      expect(item.label.length).toBeGreaterThan(0)
    }
  })
})

describe('defaultAnswerSpec', () => {
  it('matching has rows/options', () => {
    const spec = defaultAnswerSpec('matching')
    expect(spec).not.toBeNull()
    expect((spec!.rows as string[]).length).toBeGreaterThan(0)
    expect((spec!.options as string[]).length).toBeGreaterThan(0)
  })
  it('text and table have no spec', () => {
    expect(defaultAnswerSpec('text')).toBeNull()
    expect(defaultAnswerSpec('table')).toBeNull()
  })
  it('extended starts with empty fields', () => {
    expect(defaultAnswerSpec('extended')).toEqual({ fields: [] })
  })
})

describe('defaultScoringConfig', () => {
  it('extended has no strategy', () => {
    expect(defaultScoringConfig('extended')).toBeNull()
  })
  it('positional gets errors_to_score', () => {
    const config = defaultScoringConfig('matching', 2) as { errors_to_score: Record<string, number> }
    expect(config.errors_to_score[0]).toBe(2)
    expect(config.errors_to_score[1]).toBe(1)
  })
  it('multi_select uses set strategy', () => {
    const config = defaultScoringConfig('multi_select')
    expect(config).toMatchObject({ strategy: 'set', substitution_partial: true })
  })
  it('short_text uses exact + lenient', () => {
    expect(defaultScoringConfig('short_text')).toMatchObject({ strategy: 'exact', mode: 'lenient' })
  })
})

describe('validateAnswerSpec', () => {
  it('accepts null for non-extended', () => {
    expect(validateAnswerSpec('matching', null)).toEqual([])
  })
  it('requires fields for extended', () => {
    const errors = validateAnswerSpec('extended', null)
    expect(errors.length).toBeGreaterThan(0)
  })
  it('rejects unknown type', () => {
    expect(validateAnswerSpec('unknown', {}).length).toBeGreaterThan(0)
  })
  it('matching needs rows and options', () => {
    expect(validateAnswerSpec('matching', { rows: [], options: ['1', '2'] }).length).toBeGreaterThan(0)
    expect(validateAnswerSpec('matching', { rows: ['А'], options: [] }).length).toBeGreaterThan(0)
    expect(validateAnswerSpec('matching', { rows: ['А'], options: ['1', '2'] })).toEqual([])
  })
  it('short_text needs accepted', () => {
    const errors = validateAnswerSpec('short_text', { accepted: [], mode: 'lenient' })
    expect(errors.length).toBeGreaterThan(0)
  })
  it('short_text validates mode', () => {
    const errors = validateAnswerSpec('short_text', { accepted: ['x'], mode: 'wrong' })
    expect(errors.join(' ')).toContain('mode')
  })
})

describe('validateScoringConfig', () => {
  it('accepts null', () => {
    expect(validateScoringConfig(null)).toEqual([])
  })
  it('requires strategy', () => {
    expect(validateScoringConfig({}).length).toBeGreaterThan(0)
  })
  it('rejects unknown strategy', () => {
    const errors = validateScoringConfig({ strategy: 'nope' })
    expect(errors.join(' ')).toContain('nope')
  })
})

describe('validateTaskSpec', () => {
  it('fails when matching lacks key', () => {
    const errors = validateTaskSpec({ answer_type: 'matching', key: '', answer_spec: defaultAnswerSpec('matching') })
    expect(errors.join(' ')).toContain('key')
  })
  it('passes when key present', () => {
    const errors = validateTaskSpec({ answer_type: 'matching', key: '12', answer_spec: defaultAnswerSpec('matching') })
    expect(errors).toEqual([])
  })
})
