import { ChevronRight, Home, KeyRound, Plus, Settings, Users } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { AvatarStack } from '@/components/Avatar'
import { CardGrid } from '@/components/CardGrid'
import { Empty, ErrorState, Loading } from '@/components/States'
import { Button } from '@/components/ui/button'
import { IconButton } from '@/components/ui/tooltip'
import { AccountMenu } from '@/features/auth/AccountMenu'
import type { Family } from '@/types'
import { CreateFamilyDialog, JoinFamilyDialog } from './FamilyDialogs'
import { FamilySettingsDialog } from './FamilySettingsDialog'
import { useFamilies } from './hooks'

export function FamiliesPage() {
  const families = useFamilies()
  const navigate = useNavigate()
  const [creating, setCreating] = useState(false)
  const [joining, setJoining] = useState(false)
  const [settingsFor, setSettingsFor] = useState<string | null>(null)

  return (
    <>
      <AppHeader
        title="我的家庭"
        actions={
          <>
            <IconButton label="加入家庭" onClick={() => setJoining(true)}>
              <KeyRound className="h-5 w-5" />
            </IconButton>
            <IconButton label="建立家庭" onClick={() => setCreating(true)}>
              <Plus className="h-5 w-5" />
            </IconButton>
            <AccountMenu />
          </>
        }
      />
      <Page>
        {families.isPending ? (
          <Loading />
        ) : families.isError ? (
          <ErrorState error={families.error} onRetry={() => families.refetch()} />
        ) : families.data.length === 0 ? (
          <Empty icon={<Home className="h-10 w-10" />} title="還沒有加入任何家庭">
            <div className="flex flex-wrap justify-center gap-2">
              <Button onClick={() => setCreating(true)}>
                <Plus className="h-4 w-4" /> 建立家庭
              </Button>
              <Button variant="outline" onClick={() => setJoining(true)}>
                <KeyRound className="h-4 w-4" /> 使用邀請碼加入
              </Button>
            </div>
          </Empty>
        ) : (
          <CardGrid>
            {families.data.map((f) => (
              <FamilyCard key={f.id} family={f} onSettings={() => setSettingsFor(f.id)} />
            ))}
          </CardGrid>
        )}
      </Page>
      <CreateFamilyDialog open={creating} onOpenChange={setCreating} onCreated={(f) => navigate(`/families/${f.id}`)} />
      <JoinFamilyDialog open={joining} onOpenChange={setJoining} onJoined={(f) => navigate(`/families/${f.id}`)} />
      {settingsFor && (
        <FamilySettingsDialog familyId={settingsFor} open onOpenChange={(o) => !o && setSettingsFor(null)} />
      )}
    </>
  )
}

function FamilyCard({ family, onSettings }: { family: Family; onSettings: () => void }) {
  return (
    <article className="group relative flex h-40 flex-col overflow-hidden rounded-2xl border border-black/5 bg-white p-4 shadow-card transition hover:shadow-card-hover">
      <div className="flex items-start justify-between gap-2">
        <h2 className="line-clamp-2 text-base font-semibold">
          <Link to={`/families/${family.id}`} className="after:absolute after:inset-0 after:rounded-2xl focus-visible:outline-none">
            {family.name}
          </Link>
        </h2>
        <IconButton label="家庭設定" size="sm" className="relative z-10 -mr-1 -mt-1" onClick={onSettings}>
          <Settings className="h-4 w-4" />
        </IconButton>
      </div>
      <div className="mt-auto flex items-end justify-between gap-2 pt-4">
        <div className="min-w-0 space-y-1.5">
          <AvatarStack people={family.members.map((m) => ({ id: m.user_id, name: m.display_name }))} />
          <p className="flex items-center gap-1 truncate text-xs text-slate-500">
            <Users className="h-3.5 w-3.5 shrink-0" aria-hidden />
            <span className="sr-only">成員人數</span>
            {family.member_count}
            <span className="truncate">· {family.members.map((m) => m.display_name).join('、')}</span>
          </p>
        </div>
        <ChevronRight className="h-5 w-5 shrink-0 text-slate-400 transition group-hover:translate-x-0.5" aria-hidden />
      </div>
    </article>
  )
}
