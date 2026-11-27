import * as PopoverPrimitive from '@radix-ui/react-popover'
import type { ReactNode } from 'react'
import { cn } from '@/utils/cn'

export const Popover = PopoverPrimitive.Root
export const PopoverTrigger = PopoverPrimitive.Trigger
export const PopoverClose = PopoverPrimitive.Close

export function PopoverContent({
  children,
  className,
  align = 'center',
  label,
}: {
  children: ReactNode
  className?: string
  align?: 'start' | 'center' | 'end'
  label?: string
}) {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content
        align={align}
        sideOffset={6}
        collisionPadding={12}
        aria-label={label}
        className={cn('z-50 rounded-xl border border-slate-200 bg-white p-3 shadow-lg animate-fade-in', className)}
        onClick={(e) => e.stopPropagation()}
      >
        {children}
      </PopoverPrimitive.Content>
    </PopoverPrimitive.Portal>
  )
}
