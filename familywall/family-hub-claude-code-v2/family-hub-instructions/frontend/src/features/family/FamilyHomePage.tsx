import { ChevronRight, LayoutGrid, Settings } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { AvatarStack } from '@/components/Avatar'
import { CardGrid } from '@/components/CardGrid'
import { Empty, ErrorState, Loading } from '@/components/States'
import { IconButton } from '@/components/ui/tooltip'
import { MODULES } from '@/modules/registry'
import { cn } from '@/utils/cn'
import { FamilySettingsDialog } from './FamilySettingsDialog'
import { useFamily, useModules } from './hooks'

export function FamilyHomePage() {
  const { familyId = '' } = useParams()
  const family = useFamily(familyId)
  const modules = useModules(familyId)
  const [settings, setSettings] = useState(false)

  if (family.isPending) return <Loading />
  if (family.isError) return <ErrorState error={family.error} onRetry={() => family.refetch()} />

  const enabled = (modules.data ?? [])
    .filter((m) => m.enabled)
    .map((m) => ({ info: m, def: MODULES.find((d) => d.key === m.key) }))
    .filter((x): x is { info: typeof x.info; def: NonNullable<typeof x.def> } => !!x.def)

  return (
    <>
      <AppHeader
        backTo="/"
        title={family.data.name}
        actions={
          <IconButton label="家庭設定" onClick={() => setSettings(true)}>
            <Settings className="h-5 w-5" />
          </IconButton>
        }
      />
      <Page>
        <div className="mb-5 flex items-center gap-3">
          <AvatarStack people={family.data.members.map((m) => ({ id: m.user_id, name: m.display_name }))} max={6} />
          <span className="text-sm text-slate-500">{family.data.member_count} 位成員</span>
        </div>
        {modules.isPending ? (
          <Loading />
        ) : modules.isError ? (
          <ErrorState error={modules.error} onRetry={() => modules.refetch()} />
        ) : enabled.length === 0 ? (
          <Empty icon={<LayoutGrid className="h-10 w-10" />} title="所有功能都已停用">
            <p className="text-sm text-slate-500">家庭管理員可以在設定中重新啟用。</p>
          </Empty>
        ) : (
          <CardGrid>
            {enabled.map(({ info, def }) => {
              const Icon = def.icon
              return (
                <Link
                  key={def.key}
                  to={def.path(familyId)}
                  className={cn('group flex h-40 flex-col overflow-hidden rounded-2xl border p-4 shadow-card transition hover:shadow-card-hover', def.card)}
                >
                  <span className={cn('flex h-11 w-11 items-center justify-center rounded-xl', def.tint)}>
                    <Icon className="h-6 w-6" aria-hidden />
                  </span>
                  <span className="mt-auto pt-4">
                    <span className="flex items-center justify-between gap-1">
                      <span className="font-semibold">{def.title}</span>
                      <ChevronRight className="h-5 w-5 text-slate-400 transition group-hover:translate-x-0.5" aria-hidden />
                    </span>
                    <span className="mt-0.5 block truncate text-xs text-slate-700">{def.summary(info.summary)}</span>
                  </span>
                </Link>
              )
            })}
          </CardGrid>
        )}
      </Page>
      {settings && <FamilySettingsDialog familyId={familyId} open onOpenChange={setSettings} />}
    </>
  )
}
