import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { Note } from '@/types'
import { DEFAULT_FILTERS, activeFilterCount, filtersToQuery, sortNotes } from './meta'
import { NoteCard } from './NoteCard'
import { NoteDialog } from './NoteDialog'
import { FilterPopover } from './FilterPopover'

const note = (over: Partial<Note> = {}): Note => ({
  id: 'n1', title: '繳房租', content: '轉帳給房東', category: 'finance', shared: false,
  event_date: '2025-03-31', effective_date: '2025-03-31', days_until: 2, period_enabled: false, period_type: null,
  owner: { id: 'u1', display_name: 'Alice' }, permissions: { can_edit: true }, created_at: '', updated_at: '', ...over,
})

const wrap = (ui: ReactElement) => render(<TooltipProvider>{ui}</TooltipProvider>)

describe('NoteDialog', () => {
  it('create mode has only title and content and sends only those', async () => {
    const onSubmit = vi.fn()
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={onSubmit} />)
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('heading', { name: '新增便利貼' })).toBeInTheDocument()
    const inputs = dialog.querySelectorAll('input, textarea, select')
    expect(inputs).toHaveLength(2)
    await userEvent.type(within(dialog).getByLabelText('標題'), '  買菜 ')
    await userEvent.type(within(dialog).getByLabelText('內容'), '青菜')
    await userEvent.click(within(dialog).getByRole('button', { name: '儲存' }))
    expect(onSubmit).toHaveBeenCalledWith({ title: '買菜', content: '青菜' })
  })

  it('requires a title', async () => {
    const onSubmit = vi.fn()
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={onSubmit} />)
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('請輸入標題')
  })

  it('shows server errors', () => {
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={() => {}} error="伺服器錯誤" />)
    expect(screen.getByRole('alert')).toHaveTextContent('伺服器錯誤')
  })

  it('is read-only for shared notes from others', () => {
    wrap(<NoteDialog open onOpenChange={() => {}} note={note({ shared: true, permissions: { can_edit: false } })} onSubmit={() => {}} />)
    expect(screen.queryByRole('button', { name: '儲存' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '刪除便利貼' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('標題')).toHaveAttribute('readonly')
    expect(screen.getByText(/由 Alice 分享/)).toBeInTheDocument()
  })
})

describe('NoteCard', () => {
  it('owner controls patch metadata directly', async () => {
    const onPatch = vi.fn()
    wrap(<NoteCard note={note()} onOpen={() => {}} onPatch={onPatch} />)
    await userEvent.click(screen.getByRole('button', { name: /私人，點擊與家人共享/ }))
    expect(onPatch).toHaveBeenLastCalledWith({ shared: true })
    await userEvent.click(screen.getByRole('button', { name: /開啟週期提醒/ }))
    expect(onPatch).toHaveBeenLastCalledWith({ period_enabled: true })
  })

  it('colours the card by days until the date', () => {
    wrap(<NoteCard note={note({ days_until: 2 })} onOpen={() => {}} onPatch={() => {}} />)
    expect(screen.getByTestId('note-card')).toHaveStyle({ backgroundColor: '#FFE477' })
  })

  it('renders active recurrence with cycle text, inactive faded', () => {
    const { rerender } = wrap(<NoteCard note={note()} onOpen={() => {}} onPatch={() => {}} />)
    expect(screen.getByRole('button', { name: /開啟週期提醒/ })).toHaveClass('opacity-40')
    rerender(
      <TooltipProvider>
        <NoteCard note={note({ period_enabled: true, period_type: 'quarterly' })} onOpen={() => {}} onPatch={() => {}} />
      </TooltipProvider>,
    )
    expect(screen.getByRole('button', { name: /週期：每季，點擊變更/ })).toHaveTextContent('每季')
    expect(screen.getByRole('button', { name: /點擊關閉週期/ })).not.toHaveClass('opacity-40')
  })

  it('disables every control for read-only shared notes but still opens the text', async () => {
    const onOpen = vi.fn()
    const onPatch = vi.fn()
    wrap(
      <NoteCard note={note({ shared: true, permissions: { can_edit: false } })} onOpen={onOpen} onPatch={onPatch} />,
    )
    const card = screen.getByTestId('note-card')
    const controls = within(card).getAllByRole('button').filter((b) => !b.getAttribute('aria-label')?.startsWith('查看'))
    expect(controls.length).toBeGreaterThanOrEqual(4)
    controls.forEach((b) => expect(b).toBeDisabled())
    await userEvent.click(within(card).getByRole('button', { name: /查看：繳房租/ }))
    expect(onOpen).toHaveBeenCalled()
    expect(onPatch).not.toHaveBeenCalled()
  })
})

describe('filters', () => {
  it('builds server query params', () => {
    expect(filtersToQuery(DEFAULT_FILTERS)).toEqual({})
    expect(
      filtersToQuery({ q: ' 房租 ', share: 'shared', category: 'finance', task_type: 'periodic', include_expired: false }),
    ).toEqual({ q: '房租', share: 'shared', category: 'finance', task_type: 'periodic', include_expired: 'false' })
    expect(activeFilterCount({ ...DEFAULT_FILTERS, share: 'private', include_expired: false })).toBe(2)
  })

  it('popover changes filters', async () => {
    const onChange = vi.fn()
    wrap(<FilterPopover filters={DEFAULT_FILTERS} onChange={onChange} />)
    await userEvent.click(screen.getByRole('button', { name: '篩選' }))
    await userEvent.click(screen.getByLabelText('共享'))
    expect(onChange).toHaveBeenLastCalledWith({ share: 'shared' })
    await userEvent.click(screen.getByLabelText('顯示已過期'))
    expect(onChange).toHaveBeenLastCalledWith({ include_expired: false })
    await userEvent.selectOptions(screen.getByLabelText('分類'), 'birthday')
    expect(onChange).toHaveBeenLastCalledWith({ category: 'birthday' })
  })

  it('sorts like the server: upcoming asc, undated, expired desc', () => {
    const mk = (id: string, d: number | null) => note({ id, days_until: d })
    const ids = sortNotes([mk('e2', -5), mk('u', null), mk('t', 0), mk('e1', -1), mk('s', 3)]).map((n) => n.id)
    expect(ids).toEqual(['t', 's', 'u', 'e1', 'e2'])
  })
})

describe('weighted text limits (title 40 / content 200)', () => {
  const titleBox = () => screen.getByLabelText('標題') as HTMLInputElement
  const contentBox = () => screen.getByLabelText('內容') as HTMLTextAreaElement

  it('shows used/limit counters with ASCII=1 and CJK=2', async () => {
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={() => {}} />)
    await userEvent.type(titleBox(), 'ab 買菜')
    expect(screen.getByTestId('counter-標題')).toHaveTextContent('7/40')
    await userEvent.type(contentBox(), 'a\nb')
    expect(screen.getByTestId('counter-內容')).toHaveTextContent('3/200')
  })

  it('blocks saving when the title is over the limit and never truncates input', async () => {
    const onSubmit = vi.fn()
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={onSubmit} />)
    await userEvent.type(titleBox(), '一二三四五六七八九十一二三四五六七八九十一') // 21 CJK = 42
    expect(titleBox().value).toHaveLength(21)
    expect(screen.getByTestId('counter-標題')).toHaveTextContent('42/40')
    expect(screen.getByRole('alert')).toHaveTextContent('標題超過上限（42/40）')
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).not.toHaveBeenCalled()
    await userEvent.type(titleBox(), '{Backspace}')
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).toHaveBeenCalledWith({ title: '一二三四五六七八九十一二三四五六七八九十', content: '' })
  })

  it('accepts pasted text and validates it without truncating', async () => {
    const onSubmit = vi.fn()
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={onSubmit} />)
    await userEvent.type(titleBox(), 'x')
    contentBox().focus()
    await userEvent.paste('中'.repeat(101)) // 202 units
    expect(contentBox().value).toHaveLength(101)
    expect(screen.getByTestId('counter-內容')).toHaveTextContent('202/200')
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('does not validate or interrupt while an IME is composing', () => {
    wrap(<NoteDialog open onOpenChange={() => {}} note={null} onSubmit={() => {}} />)
    const box = titleBox()
    fireEvent.compositionStart(box)
    // pre-edit text (e.g. zhuyin keys) is long, but must not trigger errors or be cut
    fireEvent.change(box, { target: { value: 'ㄓㄨˋㄧㄣ'.repeat(10) } })
    expect(box.value).toBe('ㄓㄨˋㄧㄣ'.repeat(10))
    expect(screen.getByTestId('counter-標題')).toHaveTextContent('0/40')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '儲存' })).toBeDisabled()
    fireEvent.change(box, { target: { value: '注音' } })
    fireEvent.compositionEnd(box)
    expect(screen.getByTestId('counter-標題')).toHaveTextContent('4/40')
    expect(screen.getByRole('button', { name: '儲存' })).toBeEnabled()
  })

  it('existing oversized notes stay readable; editing only the title sends only the title', async () => {
    const onSubmit = vi.fn()
    const long = '長'.repeat(150) // 300 units, saved before the new limit
    wrap(<NoteDialog open onOpenChange={() => {}} note={note({ content: long })} onSubmit={onSubmit} />)
    expect(contentBox().value).toBe(long)
    expect(screen.getByRole('alert')).toHaveTextContent('修改內容時請縮短')
    await userEvent.clear(titleBox())
    await userEvent.type(titleBox(), '新標題')
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).toHaveBeenCalledWith({ title: '新標題' })
  })

  it('editing the oversized content itself is blocked until shortened', async () => {
    const onSubmit = vi.fn()
    wrap(<NoteDialog open onOpenChange={() => {}} note={note({ content: '長'.repeat(150) })} onSubmit={onSubmit} />)
    await userEvent.type(contentBox(), '!')
    await userEvent.click(screen.getByRole('button', { name: '儲存' }))
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('card clamps the title to 2 lines and content to 4 lines', () => {
    wrap(<NoteCard note={note({ title: 'T'.repeat(40), content: '內'.repeat(100) })} onOpen={() => {}} onPatch={() => {}} />)
    expect(screen.getByTestId('note-title')).toHaveClass('line-clamp-2')
    expect(screen.getByTestId('note-content')).toHaveClass('line-clamp-4')
    expect(screen.getByTestId('note-card')).toHaveClass('h-56')
  })
})
