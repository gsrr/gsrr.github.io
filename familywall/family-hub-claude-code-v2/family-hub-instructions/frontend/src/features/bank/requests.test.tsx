import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { AccountDetail, BankRequest } from '@/types'
import { CreateAccountDialog } from './BankDialogs'
import { RequestDialog, RequestList } from './Requests'

const account: AccountDetail = {
  id: 'a1', display_name: 'Bob', owner: { id: 'u2', display_name: 'Bob' }, depositor_label: null, currency: 'TWD',
  opening_date: '2026-01-01', balance: '10000.00', annual_rate: '5', created_at: '', cumulative_interest: '0.00',
  can_write: false, rates: [], balance_series: [], reserved_amount: '8000.00', available_balance: '2000.00',
  is_depositor: true, can_request: true, direct_entry_types: [], auto_interest: true, settled_through: null,
}

const req = (over: Partial<BankRequest> = {}): BankRequest => ({
  id: 'r1', account_id: 'a1', account_name: 'Bob', kind: 'withdrawal', amount: '8000.00', memo: null,
  status: 'pending_banker_confirmation', requested_by: { id: 'u2', display_name: 'Bob' }, created_at: '2026-11-27T02:00:00Z',
  banker_confirmed_at: null, depositor_confirmed_at: null, closed_at: null, reject_reason: null, ledger_transaction_id: null,
  actions: { banker_confirm: false, reject: false, cancel: false, depositor_confirm: false }, ...over,
})

function mockApi() {
  const calls: { method: string; path: string; body: unknown }[] = []
  document.cookie = 'fh_csrf=tok; path=/'
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, '').split('?')[0]
      calls.push({ method: String(init.method), path, body: init.body ? JSON.parse(String(init.body)) : null })
      if (path.endsWith('/members') || path === '/families/f1') return new Response(JSON.stringify({ id: 'f1', name: 'x', members: [], my_role: 'admin', member_count: 0 }))
      if (path.endsWith('/requests') && init.method === 'POST') return new Response(JSON.stringify(req()), { status: 201 })
      if (/\/requests\/r1\//.test(path)) return new Response(JSON.stringify(req({ status: 'completed' })))
      return new Response('{}')
    }),
  )
  return calls
}

function renderUi(ui: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TooltipProvider>{ui}</TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('account opening', () => {
  it('has no manual opening date field', () => {
    mockApi()
    renderUi(<CreateAccountDialog familyId="f1" open onOpenChange={() => {}} />)
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).queryByLabelText('開戶日期')).not.toBeInTheDocument()
    expect(dialog.querySelector('input[type=date]')).toBeNull()
    expect(screen.getByTestId('opening-note')).toHaveTextContent('開戶日期與時間由系統自動記錄')
  })
})

describe('RequestDialog (depositor)', () => {
  it('a withdrawal above the available balance cannot be submitted', async () => {
    const calls = mockApi()
    renderUi(<RequestDialog familyId="f1" account={account} kind="withdrawal" onOpenChange={() => {}} />)
    expect(screen.getByText('NT$ 2,000.00')).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('金額（NT$）'), '2000.01')
    expect(screen.getByText('超過可用餘額')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '送出申請' }))
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('submits kind, amount string, memo and an idempotency key; no date, no status', async () => {
    const calls = mockApi()
    const close = vi.fn()
    renderUi(<RequestDialog familyId="f1" account={account} kind="deposit" onOpenChange={close} />)
    await userEvent.type(screen.getByLabelText('金額（NT$）'), '500')
    await userEvent.type(screen.getByLabelText('備註（選填）'), '壓歲錢')
    await userEvent.click(screen.getByRole('button', { name: '送出申請' }))
    const post = calls.find((c) => c.method === 'POST')!
    expect(post.path).toBe('/families/f1/bank/accounts/a1/requests')
    expect(post.body).toMatchObject({ kind: 'deposit', amount: '500', memo: '壓歲錢' })
    expect(Object.keys(post.body as object).sort()).toEqual(['amount', 'idempotency_key', 'kind', 'memo'])
    expect(close).toHaveBeenCalledWith(false)
  })
})

describe('RequestList', () => {
  it('pending requests are highlighted; only allowed actions are shown and they call the server', async () => {
    const calls = mockApi()
    renderUi(
      <RequestList
        familyId="f1"
        requests={[
          req({ actions: { banker_confirm: true, reject: true, cancel: false, depositor_confirm: false } }),
          req({ id: 'r2', kind: 'deposit', amount: '1.00', status: 'rejected', reject_reason: '金額錯誤' }),
        ]}
      />,
    )
    const [pending, closed] = screen.getAllByTestId('request-row')
    expect(pending).toHaveAttribute('data-status', 'pending_banker_confirmation')
    expect(pending.className).toContain('bg-amber-50')
    expect(closed.className).not.toContain('bg-amber-50')
    expect(within(closed).getByText('拒絕原因：金額錯誤')).toBeInTheDocument()
    expect(within(closed).queryAllByRole('button')).toHaveLength(0)
    expect(within(pending).queryByRole('button', { name: /確認收到款項/ })).not.toBeInTheDocument()
    await userEvent.click(within(pending).getByRole('button', { name: '確認已交付款項' }))
    expect(calls.find((c) => c.method === 'POST')!.path).toBe('/families/f1/bank/accounts/a1/requests/r1/banker-confirm')
  })

  it('depositor: confirm receipt after delivery, cancel before confirmation', async () => {
    const calls = mockApi()
    renderUi(
      <RequestList
        familyId="f1"
        requests={[
          req({ status: 'pending_depositor_confirmation', actions: { banker_confirm: false, reject: false, cancel: false, depositor_confirm: true } }),
          req({ id: 'r3', kind: 'deposit', actions: { banker_confirm: false, reject: false, cancel: true, depositor_confirm: false } }),
        ]}
      />,
    )
    expect(screen.getAllByTestId('request-status').map((s) => s.textContent)).toEqual(['等待存款人確認收到', '等待銀行管理者確認'])
    await userEvent.click(screen.getByRole('button', { name: '確認收到款項' }))
    await userEvent.click(screen.getByRole('button', { name: '取消申請' }))
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual([
      '/families/f1/bank/accounts/a1/requests/r1/depositor-confirm',
      '/families/f1/bank/accounts/a1/requests/r3/cancel',
    ])
  })

  it('banker reject needs a reason', async () => {
    const calls = mockApi()
    renderUi(<RequestList familyId="f1" requests={[req({ actions: { banker_confirm: true, reject: true, cancel: false, depositor_confirm: false } })]} />)
    await userEvent.click(screen.getByRole('button', { name: '拒絕' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('button', { name: '拒絕申請' })).toBeDisabled()
    await userEvent.type(within(dialog).getByLabelText('原因'), '本月不提款')
    await userEvent.click(within(dialog).getByRole('button', { name: '拒絕申請' }))
    expect(calls.find((c) => c.method === 'POST')).toMatchObject({ path: '/families/f1/bank/accounts/a1/requests/r1/reject', body: { reason: '本月不提款' } })
  })
})
