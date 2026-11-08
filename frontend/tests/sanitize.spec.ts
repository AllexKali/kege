import { describe, expect, it } from 'vitest'

import { sanitizeHtml } from '../app/utils/sanitize'

const MEDIA_ID = '123e4567-e89b-12d3-a456-426614174000'

describe('sanitizeHtml: ссылки на медиа', () => {
  it('убирает src без UUID, чтобы не было GET /api/v1/media/ 405', () => {
    const html = '<p><img src="https://platformtutor.ru/api/v1/media/" alt="битая картинка"></p>'

    const result = sanitizeHtml(html)

    expect(result).not.toContain('/api/v1/media/')
    expect(result).toContain('alt="битая картинка"')
  })

  it('убирает href без UUID', () => {
    const html = '<p><a href="/api/v1/media/">файл</a></p>'

    const result = sanitizeHtml(html)

    expect(result).not.toContain('/api/v1/media/')
    expect(result).toContain('файл')
  })

  it('оставляет корректную ссылку на медиа', () => {
    const html = `<p><img src="/api/v1/media/${MEDIA_ID}" alt="картинка"></p>`

    const result = sanitizeHtml(html)

    expect(result).toContain(`/api/v1/media/${MEDIA_ID}`)
  })

  it('оставляет корректную ссылку с query-параметрами', () => {
    const html = `<a href="https://platformtutor.ru/api/v1/media/${MEDIA_ID}?download=1">файл</a>`

    const result = sanitizeHtml(html)

    expect(result).toContain(`/api/v1/media/${MEDIA_ID}?download=1`)
  })

  it('не трогает обычные ссылки и картинки', () => {
    const html = '<p><a href="https://example.com/file">сайт</a><img src="/logo.png"></p>'

    const result = sanitizeHtml(html)

    expect(result).toContain('https://example.com/file')
    expect(result).toContain('/logo.png')
  })
})
