import { cn } from '@/utils/cn'

const PALETTE = ['bg-sky-200', 'bg-rose-200', 'bg-amber-200', 'bg-emerald-200', 'bg-violet-200', 'bg-orange-200', 'bg-teal-200', 'bg-pink-200']

function hash(s: string): number {
  let h = 0
  for (const ch of s) h = (h * 31 + ch.codePointAt(0)!) >>> 0
  return h
}

export function initial(name: string): string {
  const trimmed = name.trim()
  return trimmed ? Array.from(trimmed)[0].toUpperCase() : '?'
}

export function Avatar({ name, id, className }: { name: string; id: string; className?: string }) {
  return (
    <span
      title={name}
      className={cn(
        'inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold text-slate-700 ring-2 ring-white',
        PALETTE[hash(id) % PALETTE.length],
        className,
      )}
    >
      {initial(name)}
    </span>
  )
}

export function AvatarStack({ people, max = 4 }: { people: { id: string; name: string }[]; max?: number }) {
  const shown = people.slice(0, max)
  const rest = people.length - shown.length
  return (
    <div className="flex -space-x-2" aria-label={people.map((p) => p.name).join('、')}>
      {shown.map((p) => (
        <Avatar key={p.id} id={p.id} name={p.name} />
      ))}
      {rest > 0 && (
        <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-slate-200 text-xs font-medium text-slate-600 ring-2 ring-white">
          +{rest}
        </span>
      )}
    </div>
  )
}
