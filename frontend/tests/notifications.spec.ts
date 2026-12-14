import { describe, expect, it } from 'vitest'

import { notificationTarget } from '../app/utils/notifications'

describe('notificationTarget', () => {
  it('uses the attempt route for current notifications', () => {
    expect(notificationTarget({ entity_type: 'attempt', entity_id: 'a/1' }))
      .toBe('/dashboard/results/a%2F1')
  })

  it('does not use an answer id as an attempt route', () => {
    expect(notificationTarget({ entity_type: 'answer', entity_id: 'answer-1' })).toBeNull()
    expect(notificationTarget({ entity_type: 'review', entity_id: 'answer-1' })).toBeNull()
    expect(notificationTarget({ entity_type: null, entity_id: null })).toBeNull()
  })
})
