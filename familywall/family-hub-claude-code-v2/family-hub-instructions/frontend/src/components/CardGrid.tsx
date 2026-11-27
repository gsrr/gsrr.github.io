import type { ReactNode } from 'react'
import { cn } from '@/utils/cn'

/** Mobile-first grid: 1 col on very narrow, 2 on phones, 3 on tablets, 4 on desktop. */
export function CardGrid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div className={cn('grid grid-cols-1 gap-3 xs:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 sm:gap-4', className)}>
      {children}
    </div>
  )
}
