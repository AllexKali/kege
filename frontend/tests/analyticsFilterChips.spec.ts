import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

import { describe, expect, it } from 'vitest'

/**
 * Страница аналитики не монтируется в Vitest (Nuxt-рантайм не поднимается),
 * поэтому поведение chip проверяем по исходнику страницы — как в
 * journalDates.spec.ts для других страниц.
 */
const pageSource = readFileSync(
  resolve(process.cwd(), 'app/pages/dashboard/analytics.vue'),
  'utf8'
)

function sliceBetween(startMarker: string, endMarker: string): string {
  const start = pageSource.indexOf(startMarker)
  const end = pageSource.indexOf(endMarker, start + startMarker.length)
  expect(start, startMarker).toBeGreaterThanOrEqual(0)
  expect(end, endMarker).toBeGreaterThan(start)
  return pageSource.slice(start, end)
}

describe('chip активных фильтров аналитики', () => {
  it('клик открывает drawer: при закрытом — синхронизация черновика, при открытом — без сброса правок', () => {
    const handler = sliceBetween('function openFiltersFromChip', 'const overviewFilterChips')
    expect(handler).toContain('if (!filterDrawerOpen.value)')
    const guardIndex = handler.indexOf('if (!filterDrawerOpen.value)')
    const copyIndex = handler.indexOf('copyAppliedToDrafts()', guardIndex)
    const clearIndex = handler.indexOf('chip.clearDraftFilter()')
    const openIndex = handler.indexOf('filterDrawerOpen.value = true')
    expect(copyIndex).toBeGreaterThan(guardIndex)
    expect(clearIndex).toBeGreaterThan(copyIndex)
    expect(openIndex).toBeGreaterThan(clearIndex)
    // Обработчик сам не трогает применённые фильтры.
    expect(handler).not.toMatch(/\b(statusFilter|modeFilter|variantId|scopeMode)\.value\s*=(?!=)/)
    expect(pageSource).toContain('@click="openFiltersFromChip(chip)"')
    expect(pageSource).not.toContain('@click="chip.remove()"')
  })

  it('chip «Статус» чистит только draft, а не applied filter', () => {
    const statusChip = sliceBetween('id: \'status\',', 'id: \'mode\',')
    expect(statusChip).toContain('overviewDraft.statusFilter = \'all\'')
    expect(statusChip).not.toMatch(/\bstatusFilter\.value\s*=(?!=)/)
  })

  it('ни один chip не меняет applied state напрямую, но draft-очистка каждого фильтра сохранена', () => {
    const chipsRegion = sliceBetween('const overviewFilterChips', 'const activeFilterChips')
    const appliedRefs = [
      'variantId',
      'scopeMode',
      'selectedAssignmentId',
      'groupId',
      'selectedStudentIds',
      'attemptRule',
      'bestByTask',
      'statusFilter',
      'modeFilter',
      'dateFrom',
      'dateTo',
      'pageSize',
      'studentGroupId',
      'studentSubject',
      'studentsSearch'
    ]
    for (const ref of appliedRefs) {
      expect(chipsRegion, ref).not.toMatch(new RegExp(`\\b${ref}\\.value\\s*=(?!=)`))
    }
    expect(chipsRegion).not.toMatch(/applied\.\w+\s*=(?!=)/)
    expect(chipsRegion).not.toContain('remove:')

    const draftClears = [
      'overviewDraft.variantId = next',
      'overviewDraft.selectedAssignmentId = \'\'',
      'overviewDraft.groupId = \'0\'',
      'overviewDraft.selectedStudentIds = []',
      'overviewDraft.scopeMode = \'all\'',
      'overviewDraft.attemptRule = DEFAULT_ATTEMPT_RULE',
      'overviewDraft.bestByTask = false',
      'overviewDraft.statusFilter = \'all\'',
      'overviewDraft.modeFilter = \'control\'',
      'overviewDraft.dateFrom = \'\'',
      'overviewDraft.dateTo = \'\'',
      'overviewDraft.pageSize = 50',
      'studentsDraft.groupId = \'0\'',
      'studentsDraft.subject = \'all\'',
      'studentsDraft.search = \'\'',
      'dynamicsDraft.subject = defaultDynamicsSubject.value',
      'dynamicsDraft.studentId = \'\'',
      'dynamicsDraft.scope = \'student\'',
      'dynamicsDraft.groupId = \'0\'',
      'dynamicsDraft.variantId = \'\'',
      'dynamicsDraft.assignmentId = \'\'',
      'dynamicsDraft.mode = DEFAULT_DYNAMICS_MODE',
      'dynamicsDraft.attemptRule = DEFAULT_DYNAMICS_ATTEMPT_RULE',
      'dynamicsDraft.periodGranularity = DEFAULT_DYNAMICS_GRANULARITY',
      'dynamicsDraft.dateFrom = \'\'',
      'dynamicsDraft.dateTo = \'\''
    ]
    for (const draftClear of draftClears) {
      expect(chipsRegion, draftClear).toContain(draftClear)
    }
  })

  it('«Применить» переносит draft в applied и закрывает drawer, «Отмена» applied не меняет', () => {
    const apply = sliceBetween('function applyDraftFilters()', '// Списки drawer')
    expect(apply).toContain('statusFilter.value = overviewDraft.statusFilter')
    expect(apply).toContain('closeFiltersDrawer()')

    const cancel = sliceBetween('function closeFiltersDrawer()', 'function resetDraftToDefaults()')
    expect(cancel).toContain('filterDrawerOpen.value = false')
    expect(cancel).not.toMatch(/\b(statusFilter|modeFilter|variantId|scopeMode)\.value\s*=(?!=)/)
    expect(cancel).not.toContain('overviewDraft.')

    expect(pageSource).toContain('@click="applyDraftFilters"')
    expect(pageSource).toContain('@click="closeFiltersDrawer"')
  })

  it('сброс и применение черновика динамики подставляют первый доступный предмет', () => {
    const reset = sliceBetween('function resetDraftToDefaults()', 'function applyDraftFilters()')
    expect(reset).toContain('defaultDynamicsFilters()')
    expect(reset).toContain('subject: defaultDynamicsSubject.value')

    const apply = sliceBetween('function applyDraftFilters()', '// Списки drawer')
    expect(apply).toContain('subject: dynamicsDraft.subject || defaultDynamicsSubject.value')
  })

  it('chip «Предмет» динамики показывается только при отклонении от default и чистит draft в default', () => {
    expect(pageSource).toContain('subjectCatalog.value[0]?.code ?? \'\'')
    const region = sliceBetween('const dynamicsFilterChips', 'const activeFilterChips')
    expect(region).toContain('applied.subject !== defaultDynamicsSubject.value')
    const subjectChip = sliceBetween('id: \'dynamics-subject\',', 'id: \'dynamics-student\',')
    expect(subjectChip).toContain('dynamicsDraft.subject = defaultDynamicsSubject.value')
    expect(subjectChip).not.toContain('dynamicsDraft.subject = \'\'')
    expect(subjectChip).not.toMatch(/applied\.subject\s*=(?!=)/)
  })

  it('deep-link назначения динамики применяется страницей один раз и не сбрасывает ручные фильтры при remount', () => {
    const loadRegion = sliceBetween('focusedAssignment = assignments.value.find', '// На вкладке «Вариант»')
    expect(loadRegion).toContain('dynamicsInitialAssignmentApplied.value = true')
    expect(loadRegion).toContain('dynamicsFiltersForAssignment(focusedAssignment, dynamicsFilters.subject)')
    expect(pageSource).toContain(':initial-assignment-applied="dynamicsInitialAssignmentApplied"')
    expect(pageSource).toContain('@initial-assignment-applied="dynamicsInitialAssignmentApplied = true"')
  })
})
