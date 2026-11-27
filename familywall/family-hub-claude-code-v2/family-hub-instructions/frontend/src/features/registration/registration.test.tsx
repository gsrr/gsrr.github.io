import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { CanvasGame, type Challenge } from './CanvasGame'
import type { NumberParams, OddParams, ShapeParams } from './games/logic'
import { RegisterPage, type RegistrationConfig } from './RegisterPage'

const numbers: NumberParams = {
  r: 28,
  items: Array.from({ length: 9 }, (_, i) => ({ n: 9 - i, x: 40 + (i % 3) * 110, y: 40 + Math.floor(i / 3) * 110 })),
}
const challenge = (over: Partial<Challenge> = {}): Challenge => ({
  id: 'c1', game: 'number_sequence', params: numbers, attempts_left: 5, max_attempts: 5, games_required: 1, games_passed: 0, ...over,
})

async function press(name: RegExp | string, index = 0) {
  screen.getAllByRole('button', { name })[index].focus()
  await userEvent.keyboard('{Enter}')
}

async function playNumbers() {
  for (let n = 1; n <= 9; n++) await press(new RegExp(`^數字 ${n}$`))
}

describe('CanvasGame', () => {
  it('number sequence can be completed with the keyboard and submits the taps', async () => {
    const onFinish = vi.fn()
    render(<CanvasGame challenge={challenge()} attempt={0} busy={false} onFinish={onFinish} />)
    expect(screen.getByText('依照 1 到 9 的順序點擊數字。')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /開始/ }))
    const group = screen.getByRole('group')
    expect(within(group).getAllByRole('button')[0]).toHaveAccessibleName('數字 1')
    await playNumbers()
    expect(onFinish).toHaveBeenCalledTimes(1)
    const taps = onFinish.mock.calls[0][0]
    expect(taps).toHaveLength(9)
    expect(taps[0]).toMatchObject({ x: numbers.items[8].x, y: numbers.items[8].y }) // the item showing 1
    expect(screen.getByTestId('game-progress')).toHaveTextContent('進度 9 / 9')
  })

  it('shape matching pairs by shape and labels shapes for screen readers', async () => {
    const p: ShapeParams = {
      r: 30, required: 3,
      tiles: [
        { id: 0, shape: 'star', x: 40, y: 80 }, { id: 1, shape: 'heart', x: 120, y: 80 },
        { id: 2, shape: 'star', x: 200, y: 80 }, { id: 3, shape: 'cross', x: 280, y: 80 },
        { id: 4, shape: 'heart', x: 40, y: 240 }, { id: 5, shape: 'circle', x: 120, y: 240 },
        { id: 6, shape: 'cross', x: 200, y: 240 }, { id: 7, shape: 'square', x: 280, y: 240 },
      ],
    }
    const onFinish = vi.fn()
    render(<CanvasGame challenge={challenge({ game: 'shape_matching', params: p })} attempt={0} busy={false} onFinish={onFinish} />)
    await userEvent.click(screen.getByRole('button', { name: /開始/ }))
    await press('星形')
    expect(screen.getByRole('button', { name: '星形（已選取）' })).toBeInTheDocument()
    await press('星形')
    expect(screen.queryByRole('button', { name: /星形/ })).not.toBeInTheDocument() // matched pair removed
    for (const name of ['愛心', '十字']) {
      await press(new RegExp(`^${name}`))
      await press(new RegExp(`^${name}$`))
    }
    expect(onFinish).toHaveBeenCalledTimes(1)
  })

  it('odd one out advances one round per correct answer', async () => {
    const round = (odd: number) => ({
      odd,
      items: Array.from({ length: 6 }, (_, i) => ({
        x: 60 + (i % 3) * 100, y: 100 + Math.floor(i / 3) * 120, shape: i === odd ? ('triangle' as const) : ('circle' as const),
      })),
    })
    const p: OddParams = { r: 30, required: 5, rounds: [0, 1, 2, 3, 4].map(round) }
    const onFinish = vi.fn()
    render(<CanvasGame challenge={challenge({ game: 'odd_one_out', params: p })} attempt={0} busy={false} onFinish={onFinish} />)
    await userEvent.click(screen.getByRole('button', { name: /開始/ }))
    for (let i = 0; i < 5; i++) await press(/^三角形$/)
    expect(onFinish).toHaveBeenCalledTimes(1)
  })

  it('moving games offer a keyboard-operable alternative', async () => {
    const onAlt = vi.fn()
    const p = { r: 28, required: 5, segments: Array(5).fill({ x: 100, y: 100, vx: 80, vy: 60 }) }
    render(
      <CanvasGame challenge={challenge({ game: 'moving_ball', params: p })} attempt={0} busy={false} onFinish={() => {}} onRequestAccessible={onAlt} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /開始/ }))
    expect(screen.queryByRole('group')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /改用可用鍵盤操作的遊戲/ }))
    expect(onAlt).toHaveBeenCalled()
  })
})

// ---------------------------------------------------------------- registration wizard

type Handler = (body: Record<string, unknown>) => [number, unknown]

function mockApi(routes: Record<string, Handler>) {
  const calls: { path: string; body: Record<string, unknown> }[] = []
  document.cookie = 'fh_csrf=tok; path=/'
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, '').split('?')[0]
      const body = init.body ? JSON.parse(String(init.body)) : {}
      calls.push({ path, body })
      const h = routes[`${init.method} ${path}`]
      if (!h) return new Response(JSON.stringify({ detail: `unmocked ${path}` }), { status: 500 })
      const [status, data] = h(body)
      return new Response(JSON.stringify(data), { status })
    }),
  )
  return calls
}

function config(modules: RegistrationConfig['security_modules'], over: Partial<RegistrationConfig> = {}): RegistrationConfig {
  return {
    enabled: true, security_modules: modules, games_required: 1, challenge_expiry: 60, max_attempts: 5,
    email_expiry_seconds: 600, email_delivery_configured: true, ...over,
  }
}

function renderRegister() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/register']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <TooltipProvider>
          <Routes>
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/" element={<p>已登入首頁</p>} />
          </Routes>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

async function fillInfo(email = 'kid@example.com') {
  await userEvent.type(await screen.findByLabelText('帳號'), 'newbie')
  await userEvent.type(screen.getByLabelText('顯示名稱'), '新成員')
  if (email) await userEvent.type(screen.getByLabelText('Email'), email)
  await userEvent.type(screen.getByLabelText('密碼'), 'password123')
  await userEvent.click(screen.getByRole('button', { name: '下一步' }))
}

const user = { id: 'u1', username: 'newbie', display_name: '新成員' }
const FLOW = 'F'.repeat(40)

afterEach(() => {
  vi.unstubAllGlobals()
  document.cookie = 'fh_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
})

describe('RegisterPage', () => {
  it('without security modules: info step, then the account is created', async () => {
    const calls = mockApi({
      'GET /auth/registration/config': () => [200, config([])],
      'POST /auth/registration/start': () => [201, { flow_token: FLOW, steps: [] }],
      'POST /auth/register': () => [201, user],
    })
    renderRegister()
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: '註冊步驟' })).not.toBeInTheDocument()
    await fillInfo('')
    expect(await screen.findByText('已登入首頁')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/auth/register')!.body).toEqual({ flow_token: FLOW, grants: {} })
  })

  it.each([
    [['canvas_game'], ['基本資料', '遊戲驗證']],
    [['email_verification'], ['基本資料', 'Email 驗證']],
    [['canvas_game', 'email_verification'], ['基本資料', '遊戲驗證', 'Email 驗證']],
  ] as const)('shows only the enabled steps: %j', async (mods, labels) => {
    mockApi({ 'GET /auth/registration/config': () => [200, config([...mods])] })
    renderRegister()
    const steps = await screen.findByRole('list', { name: '註冊步驟' })
    expect(within(steps).getAllByRole('listitem').map((li) => li.textContent?.replace(/^\d/, ''))).toEqual(labels)
  })

  it('email is required when email verification is enabled', async () => {
    const calls = mockApi({ 'GET /auth/registration/config': () => [200, config(['email_verification'])] })
    renderRegister()
    await fillInfo('')
    expect(screen.getByText('請輸入 Email')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/auth/registration/start')).toBe(false)
  })

  it('refuses to start when email delivery is not configured', async () => {
    mockApi({ 'GET /auth/registration/config': () => [200, config(['email_verification'], { email_delivery_configured: false })] })
    renderRegister()
    expect(await screen.findByText(/尚未設定寄信服務/)).toBeInTheDocument()
  })

  it('full flow: game, email code with resend, then the account; grants are sent at the end', async () => {
    const calls = mockApi({
      'GET /auth/registration/config': () => [200, config(['canvas_game', 'email_verification'])],
      'POST /auth/registration/start': () => [201, { flow_token: FLOW, steps: ['canvas_game', 'email_verification'] }],
      'POST /auth/challenges': () => [201, challenge()],
      'POST /auth/challenges/c1/verify': () => [200, { passed: true, grant: 'GAME-GRANT', games_passed: 1, games_required: 1 }],
      'POST /auth/email/send': () => [200, { sent: true, expires_at: '', resend_after: new Date(Date.now() - 1000).toISOString() }],
      'POST /auth/email/verify': (b) =>
        b.code === '123456' ? [200, { grant: 'EMAIL-GRANT' }] : [422, { detail: '驗證碼錯誤或已過期', code: 'invalid_code' }],
      'POST /auth/register': () => [201, user],
    })
    renderRegister()
    await fillInfo()
    await userEvent.click(await screen.findByRole('button', { name: /開始/ }))
    await playNumbers()
    const codeBox = await screen.findByLabelText('驗證碼')
    expect(calls.find((c) => c.path === '/auth/email/send')!.body).toEqual({ flow_token: FLOW, game_grant: 'GAME-GRANT' })
    await userEvent.type(codeBox, '000000')
    await userEvent.click(screen.getByRole('button', { name: '驗證並建立帳號' }))
    expect(await screen.findByText('驗證碼錯誤或已過期')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /重新寄送/ }))
    await waitFor(() => expect(calls.filter((c) => c.path === '/auth/email/send')).toHaveLength(2))
    await userEvent.type(screen.getByLabelText('驗證碼'), '12a3456')
    expect(screen.getByLabelText('驗證碼')).toHaveValue('123456')
    await userEvent.click(screen.getByRole('button', { name: '驗證並建立帳號' }))
    expect(await screen.findByText('已登入首頁')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/auth/register')).toEqual({
      path: '/auth/register',
      body: { flow_token: FLOW, grants: { canvas_game: 'GAME-GRANT', email_verification: 'EMAIL-GRANT' } },
    })
    const verify = calls.find((c) => c.path === '/auth/challenges/c1/verify')!.body
    expect(Object.keys(verify).sort()).toEqual(['events', 'flow_token']) // taps only, never a score
  })

  it('a rejected game is retried, an expired one replaced', async () => {
    let verifies = 0
    const calls = mockApi({
      'GET /auth/registration/config': () => [200, config(['canvas_game'])],
      'POST /auth/registration/start': () => [201, { flow_token: FLOW, steps: ['canvas_game'] }],
      'POST /auth/challenges': () => [201, challenge()],
      'POST /auth/challenges/c1/verify': () => {
        verifies += 1
        if (verifies === 1) return [422, { detail: '未通過遊戲驗證，請再試一次', code: 'challenge_failed', attempts_left: 4 }]
        if (verifies === 2) return [422, { detail: '遊戲已逾時，請重新開始', code: 'challenge_expired' }]
        return [200, { passed: true, grant: 'G', games_passed: 1, games_required: 1 }]
      },
      'POST /auth/register': () => [201, user],
    })
    renderRegister()
    await fillInfo()
    for (let round = 0; round < 3; round++) {
      await userEvent.click(await screen.findByRole('button', { name: /開始|再玩一次/ }))
      await playNumbers()
      if (round === 0) expect(await screen.findByText('剩餘嘗試 4 次')).toBeInTheDocument()
    }
    expect(await screen.findByText('已登入首頁')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/auth/challenges')).toHaveLength(2)
  })
})
