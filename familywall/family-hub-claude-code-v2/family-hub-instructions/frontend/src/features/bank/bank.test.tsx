import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import type { AccountDetail } from '@/types'
import { todayISO } from '@/utils/dates'
import { TransactionDialog, rateError } from './BankDialogs'

// v0.6: the banker records directly only on unbound accounts (no depositor login)
const account: AccountDetail = {
  id: 'a1', display_name: '小寶', owner: null, depositor_label: '小寶', currency: 'TWD',
  opening_date: '2024-01-01', balance: '100.00', annual_rate: '5', created_at: '', cumulative_interest: '0.00',
  can_write: true, rates: [], balance_series: [],
  reserved_amount: '0.00', available_balance: '100.00', is_depositor: false, can_request: false,
  direct_entry_types: ['deposit', 'withdrawal', 'interest'], auto_interest: false, settled_through: null,
}

function renderWithProviders(ui: ReactElement) {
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

describe('TransactionDialog', () => {
  it('defaults to deposit and today, and previews the balance with exact decimals', async () => {
    renderWithProviders(<TransactionDialog familyId="f1" account={account} open onOpenChange={() => {}} />)
    expect(screen.getByLabelText('存款')).toBeChecked()
    expect(screen.getByLabelText('日期')).toHaveValue(todayISO())
    await userEvent.type(screen.getByLabelText('金額（NT$）'), '0.1')
    expect(screen.getByTestId('balance-preview')).toHaveTextContent('NT$ 100.10')
    await userEvent.click(screen.getByLabelText('提款'))
    expect(screen.getByTestId('balance-preview')).toHaveTextContent('NT$ 99.90')
  })

  it('blocks overdraft in the preview and never posts it', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    renderWithProviders(<TransactionDialog familyId="f1" account={account} open onOpenChange={() => {}} />)
    await userEvent.click(screen.getByLabelText('提款'))
    await userEvent.type(screen.getByLabelText('金額（NT$）'), '100.01')
    expect(screen.getByText('餘額不足，不可透支')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '記帳' }))
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('posts a decimal string with an idempotency key and shows server errors', async () => {
    document.cookie = 'fh_csrf=t; path=/'
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify({ detail: '餘額不足：此交易會使帳戶在某個日期出現負餘額', code: 'insufficient_balance' }), { status: 409 }),
    )
    vi.stubGlobal('fetch', fetchMock)
    renderWithProviders(<TransactionDialog familyId="f1" account={account} open onOpenChange={() => {}} />)
    await userEvent.type(screen.getByLabelText('金額（NT$）'), '12.5')
    await userEvent.click(screen.getByRole('button', { name: '記帳' }))
    const body = JSON.parse((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body as string)
    expect(body.type).toBe('deposit')
    expect(body.amount).toBe('12.5')
    expect(typeof body.amount).toBe('string')
    expect(body.idempotency_key).toMatch(/^[0-9a-f]{32}$/)
    expect(await screen.findByText(/餘額不足：此交易/)).toBeInTheDocument()
  })
})

describe('rate validation', () => {
  it('accepts 0–100 with up to four decimals', () => {
    expect(rateError('5')).toBeNull()
    expect(rateError('2.2500')).toBeNull()
    expect(rateError('100')).toBeNull()
    expect(rateError('100.5')).not.toBeNull()
    expect(rateError('-1')).not.toBeNull()
    expect(rateError('1.23456')).not.toBeNull()
  })
})
