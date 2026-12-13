// Тесты вьюера изображений с комментариями к областям (ReviewImageViewer.vue).
import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import ReviewImageViewer from '../app/components/ReviewImageViewer.vue'
import type { ReviewAnnotation } from '../app/types/api'

const ANNOTATION: ReviewAnnotation = {
  id: 'a1',
  criterion_id: null,
  points_delta: 0,
  attachment_id: 'att1',
  image_x: 0.1,
  image_y: 0.2,
  image_width: 0.3,
  image_height: 0.4,
  comment: 'Проверь'
}

function mountViewer(annotations: ReviewAnnotation[], activeId: string | null = null) {
  return mount(ReviewImageViewer, {
    props: {
      src: 'blob:img',
      filename: 'solution.png',
      attachmentId: 'att1',
      annotations,
      activeId,
      disabled: true
    },
    global: { stubs: { UButton: true } }
  })
}

describe('ReviewImageViewer', () => {
  it('рендерит рамку для комментария к изображению', () => {
    const wrapper = mountViewer([ANNOTATION])
    const box = wrapper.find('.region-box')
    expect(box.exists()).toBe(true)
    expect(box.attributes('style')).toContain('left: 10%')
    expect(box.attributes('style')).toContain('top: 20%')
    expect(box.attributes('style')).toContain('width: 30%')
    expect(box.attributes('style')).toContain('height: 40%')
  })

  it('подсвечивает активную рамку жёлтым', () => {
    const wrapper = mountViewer([ANNOTATION], 'a1')
    const box = wrapper.find('.region-box')
    expect(box.classes()).toContain('border-yellow-400')
  })

  it('отправляет hover при наведении и уходе курсора', async () => {
    const wrapper = mountViewer([ANNOTATION])
    await wrapper.find('.region-box').trigger('mouseenter')
    expect(wrapper.emitted('hover')).toEqual([['a1']])
    await wrapper.find('.region-box').trigger('mouseleave')
    expect(wrapper.emitted('hover')).toEqual([['a1'], [null]])
  })

  it('не показывает рамки чужого вложения', () => {
    const wrapper = mountViewer([{ ...ANNOTATION, attachment_id: 'other' }])
    expect(wrapper.find('.region-box').exists()).toBe(false)
  })
})
