import { describe, expect, it } from 'vitest'
import { noteColor, relativeDays, todayISO } from './dates'
import { PAGE_BACKGROUND } from '@/theme/colors'
import { weightedLength } from './textLimit'
import tailwindConfig from '../../tailwind.config.js'
import { addMoney, centsToString, formatMoney, isValidAmount, parseCents } from './money'
import { addMonths, applyNotePatch, nextOccurrence } from './recurrence'
import type { Note } from '@/types'

describe('money (no floating point)', () => {
  it('parses and formats exactly', () => {
    expect(parseCents('0.1') + parseCents('0.2')).toBe(30n)
    expect(addMoney('0.10', '0.20')).toBe('0.30')
    expect(centsToString(parseCents('9999999999999999.99') + 1n)).toBe('10000000000000000.00')
    expect(formatMoney('1234567.5')).toBe('1,234,567.50')
    expect(formatMoney('-250.5')).toBe('−250.50')
    expect(formatMoney('3.1', { sign: true })).toBe('+3.10')
  })
  it('validates amounts like the server', () => {
    for (const ok of ['1', '0.01', '100.5', '9999999999999999.99']) expect(isValidAmount(ok)).toBe(true)
    for (const bad of ['0', '0.00', '-1', '1.234', '1e3', 'abc', '', '12345678901234567']) expect(isValidAmount(bad)).toBe(false)
  })
})

describe('note colours (days until effective date)', () => {
  it.each([
    [null, '#FFFFFF'], [-1, '#C9CDD2'], [-400, '#C9CDD2'], [0, '#F3A09A'], [1, '#F5B2CF'], [2, '#FFE477'],
    [3, '#FFE477'], [4, '#FFD09A'], [7, '#FFD09A'], [8, '#A8D9A5'], [365, '#A8D9A5'],
  ])('%s -> %s', (days, colour) => {
    expect(noteColor(days as number | null)).toBe(colour)
  })
  it('relative labels', () => {
    expect(relativeDays(0)).toBe('今天')
    expect(relativeDays(1)).toBe('明天')
    expect(relativeDays(-3)).toBe('3 天前')
  })
  it('today is computed in Asia/Taipei, not UTC', () => {
    // 2025-03-01 17:30 UTC is already 2025-03-02 in Taipei
    expect(todayISO(new Date(Date.UTC(2025, 2, 1, 17, 30)))).toBe('2025-03-02')
    expect(todayISO(new Date(Date.UTC(2025, 2, 1, 15, 59)))).toBe('2025-03-01')
  })
})

describe('recurrence mirror', () => {
  it('month-end clamping and leap years', () => {
    expect(addMonths('2025-01-31', 1)).toBe('2025-02-28')
    expect(addMonths('2025-01-31', 2)).toBe('2025-03-31')
    expect(nextOccurrence('2025-01-31', 'monthly', '2025-03-01')).toBe('2025-03-31')
    expect(nextOccurrence('2024-02-29', 'yearly', '2025-01-01')).toBe('2025-02-28')
    expect(nextOccurrence('2024-02-29', 'yearly', '2027-03-01')).toBe('2028-02-29')
    expect(nextOccurrence('2025-01-01', 'biweekly', '2025-01-16')).toBe('2025-01-29')
    expect(nextOccurrence('2025-06-10', 'daily', '2025-06-10')).toBe('2025-06-10')
  })

  const base: Note = {
    id: 'n1', title: 't', content: '', category: 'general', shared: false, event_date: null, effective_date: null,
    days_until: null, period_enabled: false, period_type: null, owner: { id: 'u', display_name: 'U' },
    permissions: { can_edit: true }, created_at: '', updated_at: '',
  }

  it('enable on undated note uses today + monthly', () => {
    const n = applyNotePatch(base, { period_enabled: true }, '2025-03-10')
    expect([n.period_enabled, n.period_type, n.event_date, n.days_until]).toEqual([true, 'monthly', '2025-03-10', 0])
  })
  it('disable keeps the displayed effective date', () => {
    const on = { ...base, event_date: '2025-01-31', period_enabled: true, period_type: 'monthly' as const }
    const off = applyNotePatch(on, { period_enabled: false }, '2025-03-10')
    expect([off.event_date, off.period_type, off.effective_date]).toEqual(['2025-03-31', null, '2025-03-31'])
  })
  it('changing the cycle re-anchors on the effective date', () => {
    const on = { ...base, event_date: '2025-01-31', period_enabled: true, period_type: 'monthly' as const }
    const n = applyNotePatch(on, { period_type: 'weekly' }, '2025-03-10')
    expect([n.event_date, n.period_type]).toEqual(['2025-03-31', 'weekly'])
  })
})

describe('palette is centralised', () => {
  it('Tailwind bg-canvas equals the theme page background', () => {
    expect(tailwindConfig.theme.extend.colors.canvas).toBe(PAGE_BACKGROUND)
  })
})

describe('weighted length (mirrors backend)', () => {
  it.each([
    ['', 0], ['abc', 3], ['a b\n', 4], ['中文', 4], ['中a', 3], ['é', 2], ['é', 2] /* NFC → é */,
    ['😀', 2], ['👍🏽', 4], ['ｆ', 2] /* full-width */, ['\t', 1],
  ])('%j -> %i', (s, n) => {
    expect(weightedLength(s as string)).toBe(n)
  })
})
