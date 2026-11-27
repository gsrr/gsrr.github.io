import { Home } from 'lucide-react'
import { useState, type FormEvent, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Field, FormError, Input } from '@/components/ui/input'
import { errorMessage } from '@/services/api'
import { useLogin } from './useAuth'

export function AuthShell({
  title, children, footer, wide = false,
}: { title: string; children: ReactNode; footer: ReactNode; wide?: boolean }) {
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className={wide ? "w-full max-w-md" : "w-full max-w-sm"}>
        <div className="mb-6 flex flex-col items-center gap-2">
          <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-800 text-amber-200">
            <Home className="h-6 w-6" aria-hidden />
          </span>
          <h1 className="text-xl font-semibold">Family Hub</h1>
          <p className="text-sm text-slate-500">{title}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">{children}</div>
        <p className="mt-4 text-center text-sm text-slate-600">{footer}</p>
      </div>
    </main>
  )
}

export function LoginPage() {
  const login = useLogin()
  const navigate = useNavigate()
  const location = useLocation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const from = (location.state as { from?: string } | null)?.from ?? '/'

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!username.trim() || !password) return
    login.mutate({ username: username.trim(), password }, { onSuccess: () => navigate(from, { replace: true }) })
  }

  return (
    <AuthShell
      title="登入你的帳號"
      footer={
        <>
          還沒有帳號？
          <Link className="font-medium text-slate-900 underline-offset-4 hover:underline" to="/register">
            註冊
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="space-y-4" noValidate>
        <Field label="帳號">
          {(p) => <Input {...p} autoComplete="username" autoCapitalize="none" value={username} onChange={(e) => setUsername(e.target.value)} required />}
        </Field>
        <Field label="密碼">
          {(p) => <Input {...p} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />}
        </Field>
        <FormError message={login.isError ? errorMessage(login.error) : null} />
        <Button type="submit" className="w-full" disabled={login.isPending || !username.trim() || !password}>
          登入
        </Button>
      </form>
    </AuthShell>
  )
}

