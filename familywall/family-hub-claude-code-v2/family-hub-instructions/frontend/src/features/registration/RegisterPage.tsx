import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, MailCheck } from 'lucide-react'
import { useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Field, FormError, Input } from '@/components/ui/input'
import { AuthShell } from '@/features/auth/AuthPages'
import { ME_KEY } from '@/features/auth/useAuth'
import { api, ApiError, errorMessage } from '@/services/api'
import type { User } from '@/types'
import { cn } from '@/utils/cn'
import { CanvasGame, type Challenge } from './CanvasGame'
import type { Tap } from './games/logic'

export interface RegistrationConfig {
  enabled: boolean
  security_modules: ('canvas_game' | 'email_verification')[]
  games_required: number
  challenge_expiry: number
  max_attempts: number
  email_expiry_seconds: number
  email_delivery_configured: boolean
}

type Step = 'info' | 'game' | 'email'

const USERNAME_RE = /^[A-Za-z0-9._-]{3,32}$/
const EMAIL_RE = /^[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+$/

export function useRegistrationConfig() {
  return useQuery({
    queryKey: ['registration-config'],
    queryFn: () => api.get<RegistrationConfig>('/auth/registration/config'),
    staleTime: 60_000,
  })
}

function Steps({ steps, current }: { steps: Step[]; current: Step }) {
  const labels: Record<Step, string> = { info: '基本資料', game: '遊戲驗證', email: 'Email 驗證' }
  const idx = steps.indexOf(current)
  if (steps.length < 2) return null
  return (
    <ol className="mb-4 flex items-center gap-2 text-xs" aria-label="註冊步驟">
      {steps.map((s, i) => (
        <li key={s} className="flex items-center gap-2" aria-current={s === current ? 'step' : undefined}>
          <span
            className={cn(
              'flex h-6 w-6 items-center justify-center rounded-full border text-[11px] font-semibold',
              i < idx ? 'border-emerald-600 bg-emerald-600 text-white' : i === idx ? 'border-slate-800 bg-slate-800 text-white' : 'border-slate-300 text-slate-500',
            )}
          >
            {i < idx ? <Check className="h-3.5 w-3.5" aria-hidden /> : i + 1}
          </span>
          <span className={i === idx ? 'font-medium text-slate-800' : 'text-slate-500'}>{labels[s]}</span>
          {i < steps.length - 1 && <span className="h-px w-3 bg-slate-300" aria-hidden />}
        </li>
      ))}
    </ol>
  )
}

export function RegisterPage() {
  const config = useRegistrationConfig()
  const qc = useQueryClient()
  const navigate = useNavigate()

  const [step, setStep] = useState<Step>('info')
  const [flow, setFlow] = useState<string | null>(null)
  const grants = useRef<{ canvas_game?: string; email_verification?: string }>({})
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const modules = config.data?.security_modules ?? []
  const needGame = modules.includes('canvas_game')
  const needEmail = modules.includes('email_verification')
  const steps: Step[] = ['info', ...(needGame ? (['game'] as Step[]) : []), ...(needEmail ? (['email'] as Step[]) : [])]

  const restart = (msg: string) => {
    setFlow(null)
    grants.current = {}
    setStep('info')
    setError(msg)
  }

  const finish = async (token: string) => {
    setBusy(true)
    try {
      const user = await api.post<User>('/auth/register', { flow_token: token, grants: grants.current })
      qc.clear()
      qc.setQueryData(ME_KEY, user)
      navigate('/', { replace: true })
    } catch (e) {
      if (e instanceof ApiError && e.code === 'flow_invalid') restart('註冊流程已失效，請重新填寫')
      else setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  const advance = (token: string, from: Step) => {
    const next = steps[steps.indexOf(from) + 1]
    if (next) setStep(next)
    else void finish(token)
  }

  const shell = (children: ReactNode) => (
    <AuthShell
      title="建立新帳號"
      footer={
        <>
          已經有帳號？
          <Link className="font-medium text-slate-900 underline-offset-4 hover:underline" to="/login">登入</Link>
        </>
      }
      wide={step === 'game'}
    >
      {children}
    </AuthShell>
  )

  if (config.isPending) return shell(<p className="text-sm text-slate-500">載入中…</p>)
  if (config.isError) return shell(<FormError message={errorMessage(config.error)} />)
  if (!config.data.enabled) return shell(<p className="text-sm text-slate-600">目前未開放註冊。</p>)
  if (needEmail && !config.data.email_delivery_configured) {
    return shell(<FormError message="系統尚未設定寄信服務，暫時無法註冊，請聯絡管理員。" />)
  }

  return shell(
    <>
      <Steps steps={steps} current={step} />
      {step === 'info' && (
        <InfoStep
          needEmail={needEmail}
          busy={busy}
          error={error}
          onSubmit={async (form) => {
            setBusy(true)
            setError(null)
            try {
              const r = await api.post<{ flow_token: string }>('/auth/registration/start', form)
              setFlow(r.flow_token)
              grants.current = {}
              advance(r.flow_token, 'info')
            } catch (e) {
              setError(errorMessage(e))
            } finally {
              setBusy(false)
            }
          }}
        />
      )}
      {step === 'game' && flow && (
        <GameStep
          flow={flow}
          onPassed={(grant) => {
            grants.current.canvas_game = grant
            advance(flow, 'game')
          }}
          onRestart={restart}
        />
      )}
      {step === 'email' && flow && (
        <EmailStep
          flow={flow}
          gameGrant={grants.current.canvas_game}
          expirySeconds={config.data.email_expiry_seconds}
          onVerified={(grant) => {
            grants.current.email_verification = grant
            advance(flow, 'email')
          }}
          onRestart={restart}
        />
      )}
      {step !== 'info' && error && <FormError message={error} />}
    </>,
  )
}

function InfoStep({
  needEmail, busy, error, onSubmit,
}: {
  needEmail: boolean
  busy: boolean
  error: string | null
  onSubmit: (f: { username: string; display_name: string; password: string; email?: string }) => void
}) {
  const [form, setForm] = useState({ username: '', display_name: '', password: '', email: '' })
  const [touched, setTouched] = useState(false)
  const errors = {
    username: !USERNAME_RE.test(form.username.trim()) ? '3–32 個英文字母、數字或 . _ -' : null,
    display_name: !form.display_name.trim() ? '請輸入顯示名稱' : form.display_name.trim().length > 50 ? '最多 50 個字' : null,
    password: form.password.length < 8 ? '至少 8 個字元' : form.password.length > 128 ? '最多 128 個字元' : null,
    email: !form.email.trim()
      ? needEmail ? '請輸入 Email' : null
      : !EMAIL_RE.test(form.email.trim()) ? 'Email 格式不正確' : null,
  }
  const valid = !errors.username && !errors.display_name && !errors.password && !errors.email
  const set = (k: keyof typeof form) => (e: ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (!valid) return
    onSubmit({
      username: form.username.trim(),
      display_name: form.display_name.trim(),
      password: form.password,
      ...(form.email.trim() ? { email: form.email.trim() } : {}),
    })
  }
  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <Field label="帳號" error={touched ? errors.username : null} hint="3–32 個英文字母、數字或 . _ -">
        {(p) => <Input {...p} autoComplete="username" autoCapitalize="none" value={form.username} onChange={set('username')} />}
      </Field>
      <Field label="顯示名稱" error={touched ? errors.display_name : null}>
        {(p) => <Input {...p} autoComplete="nickname" value={form.display_name} onChange={set('display_name')} maxLength={50} />}
      </Field>
      <Field label="Email" error={touched ? errors.email : null} hint={needEmail ? '會寄送驗證碼到這個信箱' : '選填'}>
        {(p) => <Input {...p} type="email" inputMode="email" autoComplete="email" autoCapitalize="none" value={form.email} onChange={set('email')} />}
      </Field>
      <Field label="密碼" error={touched ? errors.password : null} hint="至少 8 個字元">
        {(p) => <Input {...p} type="password" autoComplete="new-password" value={form.password} onChange={set('password')} />}
      </Field>
      <FormError message={error} />
      <Button type="submit" className="w-full" disabled={busy}>
        {busy ? '處理中…' : '下一步'}
      </Button>
    </form>
  )
}

function GameStep({ flow, onPassed, onRestart }: { flow: string; onPassed: (grant: string) => void; onRestart: (msg: string) => void }) {
  const [challenge, setChallenge] = useState<Challenge | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const started = useRef(false)

  const fetchChallenge = async (accessible = false) => {
    setBusy(true)
    try {
      const ch = await api.post<Challenge>('/auth/challenges', { flow_token: flow, accessible })
      setChallenge(ch)
      setAttempt(0)
    } catch (e) {
      if (e instanceof ApiError && (e.code === 'flow_invalid' || e.code === 'too_many_challenges')) onRestart(e.message)
      else setMessage(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (started.current) return
    started.current = true
    void fetchChallenge()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const submit = async (taps: Tap[]) => {
    if (!challenge) return
    setBusy(true)
    setMessage(null)
    try {
      const r = await api.post<{ passed: boolean; grant: string | null; games_passed: number; games_required: number }>(
        `/auth/challenges/${challenge.id}/verify`,
        { flow_token: flow, events: taps },
      )
      if (r.grant) onPassed(r.grant)
      else {
        setMessage(`已完成 ${r.games_passed} / ${r.games_required} 個遊戲，請繼續下一個。`)
        await fetchChallenge()
      }
    } catch (e) {
      if (!(e instanceof ApiError)) setMessage(errorMessage(e))
      else if (e.code === 'challenge_failed') {
        const left = typeof e.data.attempts_left === 'number' ? e.data.attempts_left : undefined
        setChallenge({ ...challenge, attempts_left: left ?? challenge.attempts_left - 1 })
        setAttempt((a) => a + 1)
        setMessage('未通過驗證，請再試一次。')
      } else if (e.code === 'flow_invalid' || e.code === 'too_many_challenges') onRestart(e.message)
      else {
        // expired, exhausted or already used: a fresh random game
        setMessage(`${e.message}，已為你換一個新遊戲。`)
        await fetchChallenge()
      }
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      {challenge ? (
        <CanvasGame
          challenge={challenge}
          attempt={attempt}
          busy={busy}
          onFinish={submit}
          onRequestAccessible={() => void fetchChallenge(true)}
        />
      ) : (
        <p className="text-sm text-slate-500">{busy ? '準備遊戲中…' : ''}</p>
      )}
      {message && <p className="text-sm text-slate-700" role="status">{message}</p>}
    </div>
  )
}

function EmailStep({
  flow, gameGrant, expirySeconds, onVerified, onRestart,
}: {
  flow: string
  gameGrant?: string
  expirySeconds: number
  onVerified: (grant: string) => void
  onRestart: (msg: string) => void
}) {
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [resendAt, setResendAt] = useState(0)
  const [now, setNow] = useState(Date.now())
  const started = useRef(false)

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(id)
  }, [])

  const send = async () => {
    setBusy(true)
    setError(null)
    // a resend makes the old code useless: clear it now, never after the response (the user may
    // already be typing, or the browser may have autofilled, the new code by then)
    if (sent) setCode('')
    try {
      const r = await api.post<{ resend_after: string }>('/auth/email/send', { flow_token: flow, game_grant: gameGrant ?? null })
      setSent(true)
      // server and browser clocks may differ: count the cooldown from now, at most 60 s
      const t = Date.now()
      const cooldown = Math.min(60_000, Math.max(0, new Date(r.resend_after).getTime() - t))
      setNow(t)
      setResendAt(t + cooldown)
    } catch (e) {
      if (e instanceof ApiError && (e.code === 'flow_invalid' || e.code === 'too_many_emails' || e.code === 'game_required')) onRestart(e.message)
      else setError(errorMessage(e))
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (started.current) return
    started.current = true
    void send()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const verify = async (e: FormEvent) => {
    e.preventDefault()
    if (!/^\d{6}$/.test(code)) return setError('請輸入 6 位數字驗證碼')
    setBusy(true)
    setError(null)
    try {
      const r = await api.post<{ grant: string }>('/auth/email/verify', { flow_token: flow, code })
      onVerified(r.grant)
    } catch (err) {
      if (err instanceof ApiError && err.code === 'flow_invalid') onRestart(err.message)
      else setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const wait = Math.max(0, Math.ceil((resendAt - now) / 1000))
  return (
    <form onSubmit={verify} className="space-y-4" noValidate>
      <div className="flex gap-3 rounded-xl bg-sky-50 p-3 text-sm text-sky-900">
        <MailCheck className="mt-0.5 h-5 w-5 shrink-0" aria-hidden />
        <p>
          {sent ? '驗證碼已寄出。' : '正在寄送驗證碼…'}請到信箱收信，輸入 6 位數字驗證碼（{Math.round(expirySeconds / 60)} 分鐘內有效）。
          重新寄送後，舊的驗證碼會失效。
        </p>
      </div>
      <Field label="驗證碼">
        {(p) => (
          <Input
            {...p}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="\d{6}"
            maxLength={6}
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
            className="text-center text-lg tracking-[0.4em]"
          />
        )}
      </Field>
      <FormError message={error} />
      <div className="flex gap-2">
        <Button type="button" variant="outline" className="flex-1" disabled={busy || wait > 0} onClick={() => void send()}>
          {wait > 0 ? `重新寄送（${wait}）` : '重新寄送'}
        </Button>
        <Button type="submit" className="flex-1" disabled={busy || code.length !== 6}>
          驗證並建立帳號
        </Button>
      </div>
    </form>
  )
}
