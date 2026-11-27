import { ChevronLeft } from 'lucide-react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { IconButton } from '@/components/ui/tooltip'
import { useMe } from '@/features/auth/useAuth'
import { NotificationBell } from '@/features/notifications/NotificationBell'

/** Sticky page header: optional back button, title (+ subtitle), right-side icon actions. */
export function AppHeader({
  title,
  subtitle,
  backTo,
  actions,
  children,
}: {
  title: ReactNode
  subtitle?: ReactNode
  backTo?: string
  actions?: ReactNode
  children?: ReactNode
}) {
  const navigate = useNavigate()
  const me = useMe().data
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-canvas/90 backdrop-blur">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-1 px-2 sm:px-4">
        {backTo && (
          <IconButton
            label="返回"
            onClick={() => (window.history.length > 1 ? navigate(-1) : navigate(backTo))}
          >
            <ChevronLeft className="h-5 w-5" />
          </IconButton>
        )}
        <div className="min-w-0 flex-1 px-1">
          <h1 className="truncate text-base font-semibold sm:text-lg">{title}</h1>
          {subtitle && <div className="truncate text-xs text-slate-500">{subtitle}</div>}
        </div>
        <div className="flex items-center gap-0.5">
          {me && <NotificationBell />}
          {actions}
        </div>
      </div>
      {children}
    </header>
  )
}

export function Page({ children }: { children: ReactNode }) {
  return <main className="mx-auto max-w-6xl px-3 pb-16 pt-4 sm:px-4">{children}</main>
}
