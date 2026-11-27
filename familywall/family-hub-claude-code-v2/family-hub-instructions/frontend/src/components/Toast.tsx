import { createContext, useCallback, useContext, useState, type ReactNode } from 'react'
import { cn } from '@/utils/cn'

type Kind = 'error' | 'success'
interface ToastItem {
  id: number
  kind: Kind
  message: string
}

const ToastContext = createContext<(message: string, kind?: Kind) => void>(() => {})

let seq = 0

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([])
  const push = useCallback((message: string, kind: Kind = 'error') => {
    const id = ++seq
    setItems((xs) => [...xs, { id, kind, message }])
    window.setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), 4000)
  }, [])
  return (
    <ToastContext.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-[70] flex flex-col items-center gap-2 px-4">
        {items.map((t) => (
          <div
            key={t.id}
            role={t.kind === 'error' ? 'alert' : 'status'}
            className={cn(
              'pointer-events-auto max-w-sm rounded-xl px-4 py-2 text-sm shadow-lg animate-fade-in',
              t.kind === 'error' ? 'bg-red-600 text-white' : 'bg-slate-800 text-white',
            )}
          >
            {t.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  return useContext(ToastContext)
}
