// Тесты преобразований HTML-текста rich-редактора (`utils/richText.ts`).
import { describe, expect, it } from 'vitest'

import { looksLikeHtml, plainTextToHtml, richTextCharCount, richTextToText } from '../app/utils/richText'

describe('looksLikeHtml', () => {
  it('узнаёт разметку редактора', () => {
    expect(looksLikeHtml('<p>Текст</p>')).toBe(true)
    expect(looksLikeHtml('<ul><li>раз</li></ul>')).toBe(true)
    expect(looksLikeHtml('<strong>жирный</strong>')).toBe(true)
    expect(looksLikeHtml('Первая<br>Вторая')).toBe(true)
  })

  it('пропускает обычный текст', () => {
    expect(looksLikeHtml('Просто ответ')).toBe(false)
    expect(looksLikeHtml('5 > 3 && 2 < 4')).toBe(false)
    expect(looksLikeHtml('')).toBe(false)
    expect(looksLikeHtml(null)).toBe(false)
  })
})

describe('plainTextToHtml', () => {
  it('превращает строки обычного текста в абзацы', () => {
    expect(plainTextToHtml('Первая\nВторая')).toBe('<p>Первая</p><p>Вторая</p>')
    expect(plainTextToHtml('Первая\r\n\r\nВторая')).toBe('<p>Первая</p><p></p><p>Вторая</p>')
  })

  it('экранирует HTML-символы в обычном тексте', () => {
    expect(plainTextToHtml('5 > 3 && 2 < 4')).toBe('<p>5 &gt; 3 &amp;&amp; 2 &lt; 4</p>')
  })

  it('не трогает готовую разметку rich-редактора', () => {
    expect(plainTextToHtml('<p><strong>Готово</strong></p>')).toBe('<p><strong>Готово</strong></p>')
    expect(plainTextToHtml('')).toBe('')
    expect(plainTextToHtml(null)).toBe('')
  })
})

describe('richTextToText', () => {
  it('сохраняет границы абзацев и списков', () => {
    expect(richTextToText('<p>Один</p><p>Два</p>')).toBe('Один\nДва')
    expect(richTextToText('<ul><li>а</li><li>б</li></ul>')).toBe('а\nб')
    expect(richTextToText('Первая<br>Вторая')).toBe('Первая\nВторая')
    expect(richTextToText('<blockquote><p>Цитата</p></blockquote>')).toBe('Цитата')
  })

  it('снимает теги и раскодирует сущности', () => {
    expect(richTextToText('<p><strong>Важно</strong> &amp; <em>также</em></p>'))
      .toBe('Важно & также')
    expect(richTextToText('<p>a&nbsp;&lt;&gt;b</p>')).toBe('a <>b')
  })

  it('обычный текст возвращает как есть', () => {
    expect(richTextToText('5 > 3')).toBe('5 > 3')
    expect(richTextToText('')).toBe('')
    expect(richTextToText(null)).toBe('')
  })
})

describe('richTextCharCount', () => {
  it('считает символы без разметки', () => {
    expect(richTextCharCount('<p>Привет</p>')).toBe(6)
    expect(richTextCharCount('Привет')).toBe(6)
    expect(richTextCharCount('<p>а<br>б</p>')).toBe(3)
    expect(richTextCharCount('<p>а&nbsp;б</p>')).toBe(3)
  })

  it('границы абзацев не в счётчике (как в редакторе)', () => {
    expect(richTextCharCount('<p>a</p><p>b</p>')).toBe(2)
    expect(richTextCharCount('')).toBe(0)
    expect(richTextCharCount(null)).toBe(0)
  })
})
