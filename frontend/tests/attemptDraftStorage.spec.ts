import { describe, expect, it } from 'vitest'

import {
  pruneAttemptDrafts,
  readAttemptDraft,
  removeAttemptDraft,
  writeAttemptDraft,
  type AttemptDraft,
  type StorageLike
} from '~/utils/attemptDraftStorage'

class MemoryStorage implements StorageLike {
  private readonly values = new Map<string, string>()

  get length(): number {
    return this.values.size
  }

  getItem(key: string): string | null {
    return this.values.get(key) ?? null
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value)
  }

  removeItem(key: string): void {
    this.values.delete(key)
  }

  key(index: number): string | null {
    return [...this.values.keys()][index] ?? null
  }
}

function draft(attemptId: string, pending: string[], savedAt = 1_000): AttemptDraft {
  return {
    version: 1,
    attemptId,
    assignmentId: 7,
    savedAt,
    pending,
    answers: {
      'task-1': { user_answer: '42', payload: null },
      'task-2': { user_answer: 'ABC', payload: { fields: [] } }
    }
  }
}

describe('attemptDraftStorage', () => {
  it('сохраняет и читает черновик, отбрасывая неизвестные pending-задания', () => {
    const storage = new MemoryStorage()
    expect(writeAttemptDraft(draft('attempt-1', ['task-1', 'task-1', 'missing']), storage, 2_000)).toBe(true)

    const restored = readAttemptDraft('attempt-1', storage, 2_100)
    expect(restored?.attemptId).toBe('attempt-1')
    expect(restored?.assignmentId).toBe(7)
    expect(restored?.pending).toEqual(['task-1'])
    expect(restored?.answers['task-2']?.user_answer).toBe('ABC')
  })

  it('не смешивает черновики разных попыток', () => {
    const storage = new MemoryStorage()
    writeAttemptDraft(draft('attempt-1', ['task-1']), storage, 2_000)
    expect(readAttemptDraft('attempt-2', storage, 2_100)).toBeNull()
  })

  it('удаляет битый и просроченный черновик', () => {
    const storage = new MemoryStorage()
    storage.setItem('kege:attempt-draft:v1:broken', '{not json')
    expect(readAttemptDraft('broken', storage)).toBeNull()
    expect(storage.getItem('kege:attempt-draft:v1:broken')).toBeNull()

    writeAttemptDraft(draft('old', ['task-1']), storage, 1_000)
    expect(readAttemptDraft('old', storage, 1_000 + 8 * 24 * 60 * 60 * 1000)).toBeNull()
  })

  it('удаляет черновик после успешной отправки', () => {
    const storage = new MemoryStorage()
    writeAttemptDraft(draft('attempt-1', ['task-1']), storage, 2_000)
    removeAttemptDraft('attempt-1', storage)
    expect(readAttemptDraft('attempt-1', storage)).toBeNull()
  })

  it('ограничивает количество черновиков двадцатью самыми свежими', () => {
    const storage = new MemoryStorage()
    for (let index = 0; index < 25; index += 1) {
      const savedAt = 1_000 + index * 10
      writeAttemptDraft(draft(`attempt-${index}`, ['task-1'], savedAt), storage, savedAt)
    }
    expect(storage.length).toBe(20)
    expect(readAttemptDraft('attempt-0', storage, 2_000)).toBeNull()
    expect(readAttemptDraft('attempt-24', storage, 2_000)).not.toBeNull()
  })

  it('вычищает просроченные и битые черновики, не пропуская соседние', () => {
    const storage = new MemoryStorage()
    storage.setItem('kege:attempt-draft:v1:expired-1', JSON.stringify(draft('expired-1', [], 0)))
    storage.setItem('kege:attempt-draft:v1:valid-1', JSON.stringify(draft('valid-1', ['task-1'], 1_900)))
    storage.setItem('kege:attempt-draft:v1:broken', '{not json')
    storage.setItem('kege:attempt-draft:v1:valid-2', JSON.stringify(draft('valid-2', ['task-1'], 1_950)))

    expect(pruneAttemptDrafts(storage, 2_000)).toBe(2)
    expect(storage.length).toBe(2)
    expect(storage.getItem('kege:attempt-draft:v1:valid-1')).not.toBeNull()
    expect(storage.getItem('kege:attempt-draft:v1:valid-2')).not.toBeNull()
  })

  it('не падает без localStorage', () => {
    expect(writeAttemptDraft(draft('attempt-1', ['task-1']), null)).toBe(false)
    expect(readAttemptDraft('attempt-1', null)).toBeNull()
    expect(pruneAttemptDrafts(null)).toBe(0)
    removeAttemptDraft('attempt-1', null)
  })
})
