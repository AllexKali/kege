import { describe, expect, it, vi } from 'vitest'

import { mediaBlobUrl } from '../app/composables/useResolvedHtml'

describe('mediaBlobUrl', () => {
  it('не запрашивает медиа с пустым id', async () => {
    const fetchSpy = vi.fn()
    vi.stubGlobal('$fetch', fetchSpy)

    await expect(mediaBlobUrl('')).resolves.toBeNull()
    expect(fetchSpy).not.toHaveBeenCalled()

    vi.unstubAllGlobals()
  })
})
