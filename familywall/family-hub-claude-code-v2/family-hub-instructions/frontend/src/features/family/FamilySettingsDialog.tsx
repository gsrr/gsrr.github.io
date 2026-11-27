import { Check, Copy, LogOut, Pencil, Plus, Shield, Trash2, UserMinus } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Avatar } from '@/components/Avatar'
import { ConfirmDialog } from '@/components/ConfirmDialog'
import { useToast } from '@/components/Toast'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { FormError, Input } from '@/components/ui/input'
import { IconButton } from '@/components/ui/tooltip'
import { useMe } from '@/features/auth/useAuth'
import { MODULES } from '@/modules/registry'
import { errorMessage } from '@/services/api'
import { APP_TZ } from '@/utils/dates'
import {
  useCreateInvitation, useFamily, useInvitations, useLeaveFamily, useModules, useRemoveMember, useRenameFamily,
  useRevokeInvitation, useToggleModule,
} from './hooks'

export function FamilySettingsDialog({
  familyId, open, onOpenChange,
}: { familyId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const me = useMe().data
  const family = useFamily(familyId)
  const isAdmin = family.data?.my_role === 'admin'
  const navigate = useNavigate()
  const leave = useLeaveFamily(familyId)
  const [confirmLeave, setConfirmLeave] = useState(false)

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="家庭設定" className="max-w-lg">
      {family.isPending ? (
        <p className="text-sm text-slate-500">載入中…</p>
      ) : family.isError ? (
        <FormError message={errorMessage(family.error)} />
      ) : (
        <div className="space-y-6">
          <NameSection familyId={familyId} name={family.data.name} editable={isAdmin} />
          <section>
            <h3 className="mb-2 text-sm font-medium text-slate-500">成員（{family.data.member_count}）</h3>
            <ul className="divide-y divide-slate-100">
              {family.data.members.map((m) => (
                <MemberRow
                  key={m.user_id}
                  familyId={familyId}
                  userId={m.user_id}
                  name={m.display_name}
                  role={m.role}
                  isMe={m.user_id === me?.id}
                  canRemove={isAdmin && m.user_id !== me?.id}
                />
              ))}
            </ul>
          </section>
          {isAdmin && <InvitationSection familyId={familyId} />}
          {isAdmin && <ModuleSection familyId={familyId} />}
          <section className="border-t border-slate-100 pt-4">
            <Button variant="ghost" className="text-red-600 hover:bg-red-50" onClick={() => setConfirmLeave(true)}>
              <LogOut className="h-4 w-4" /> 離開此家庭
            </Button>
          </section>
        </div>
      )}
      <ConfirmDialog
        open={confirmLeave}
        onOpenChange={setConfirmLeave}
        title="離開家庭"
        message="離開後將無法再看到這個家庭的任何資料，需要重新邀請才能加入。"
        confirmLabel="離開"
        danger
        onConfirm={async () => {
          await leave.mutateAsync()
          onOpenChange(false)
          navigate('/', { replace: true })
        }}
      />
    </Dialog>
  )
}

function NameSection({ familyId, name, editable }: { familyId: string; name: string; editable: boolean }) {
  const rename = useRenameFamily(familyId)
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(name)
  const error = !value.trim() ? '請輸入家庭名稱' : value.trim().length > 50 ? '最多 50 個字' : null
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (error) return
    rename.mutate(value.trim(), { onSuccess: () => setEditing(false) })
  }
  if (!editing) {
    return (
      <section className="flex items-center justify-between gap-2">
        <p className="text-lg font-semibold">{name}</p>
        {editable && (
          <IconButton label="重新命名" size="sm" onClick={() => { setValue(name); setEditing(true) }}>
            <Pencil className="h-4 w-4" />
          </IconButton>
        )}
      </section>
    )
  }
  return (
    <form onSubmit={submit} className="space-y-2">
      <div className="flex gap-2">
        <Input aria-label="家庭名稱" aria-invalid={!!error} value={value} onChange={(e) => setValue(e.target.value)} maxLength={50} autoFocus />
        <IconButton label="儲存名稱" type="submit" disabled={!!error || rename.isPending}>
          <Check className="h-5 w-5" />
        </IconButton>
      </div>
      <FormError message={error ?? (rename.isError ? errorMessage(rename.error) : null)} />
    </form>
  )
}

function MemberRow({
  familyId, userId, name, role, isMe, canRemove,
}: { familyId: string; userId: string; name: string; role: string; isMe: boolean; canRemove: boolean }) {
  const remove = useRemoveMember(familyId)
  const [confirm, setConfirm] = useState(false)
  return (
    <li className="flex items-center gap-3 py-2">
      <Avatar id={userId} name={name} />
      <span className="min-w-0 flex-1 truncate text-sm">
        {name}
        {isMe && <span className="ml-1 text-xs text-slate-400">（我）</span>}
      </span>
      {role === 'admin' && (
        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
          <Shield className="h-3 w-3" aria-hidden /> 管理員
        </span>
      )}
      {canRemove && (
        <IconButton label={`移除 ${name}`} size="sm" onClick={() => setConfirm(true)}>
          <UserMinus className="h-4 w-4" />
        </IconButton>
      )}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="移除成員"
        message={`確定要將「${name}」移出這個家庭嗎？`}
        confirmLabel="移除"
        danger
        onConfirm={() => remove.mutateAsync(userId)}
      />
    </li>
  )
}

function InvitationSection({ familyId }: { familyId: string }) {
  const invitations = useInvitations(familyId, true)
  const create = useCreateInvitation(familyId)
  const revoke = useRevokeInvitation(familyId)
  const toast = useToast()
  const [fresh, setFresh] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)

  const copy = async () => {
    if (!fresh) return
    try {
      await navigator.clipboard.writeText(fresh)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      toast('無法自動複製，請手動選取邀請碼')
    }
  }

  return (
    <section>
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-medium text-slate-500">邀請</h3>
        <IconButton
          label="建立邀請碼"
          size="sm"
          disabled={create.isPending}
          onClick={() => create.mutate(undefined, { onSuccess: (inv) => setFresh(inv.token), onError: (e) => toast(errorMessage(e)) })}
        >
          <Plus className="h-4 w-4" />
        </IconButton>
      </div>
      {fresh && (
        <div className="mb-3 rounded-xl bg-amber-50 p-3">
          <p className="mb-2 text-xs text-amber-800">新的邀請碼只會顯示這一次，24 小時內有效、只能使用一次。</p>
          <div className="flex gap-2">
            <Input readOnly value={fresh} aria-label="邀請碼" onFocus={(e) => e.currentTarget.select()} className="font-mono text-xs" />
            <IconButton label={copied ? '已複製' : '複製邀請碼'} onClick={copy}>
              {copied ? <Check className="h-5 w-5 text-emerald-600" /> : <Copy className="h-5 w-5" />}
            </IconButton>
          </div>
        </div>
      )}
      {invitations.data && invitations.data.length > 0 ? (
        <ul className="space-y-1">
          {invitations.data.map((inv) => (
            <li key={inv.id} className="flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
              <span className="flex-1">
                {inv.created_by_name} 建立 · 到期{' '}
                {new Date(inv.expires_at).toLocaleString('zh-TW', {
                  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: APP_TZ,
                })}
              </span>
              <IconButton
                label="撤銷邀請"
                size="sm"
                onClick={() => revoke.mutate(inv.id, { onError: (e) => toast(errorMessage(e)) })}
              >
                <Trash2 className="h-4 w-4" />
              </IconButton>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-xs text-slate-400">目前沒有有效的邀請碼</p>
      )}
    </section>
  )
}

function ModuleSection({ familyId }: { familyId: string }) {
  const modules = useModules(familyId)
  const toggle = useToggleModule(familyId)
  const toast = useToast()
  return (
    <section>
      <h3 className="mb-2 text-sm font-medium text-slate-500">功能</h3>
      <ul className="space-y-1">
        {modules.data?.map((m) => {
          const def = MODULES.find((d) => d.key === m.key)
          if (!def) return null
          const Icon = def.icon
          return (
            <li key={m.key} className="flex items-center gap-3 rounded-lg px-1 py-1.5">
              <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${def.tint}`}>
                <Icon className="h-4 w-4" aria-hidden />
              </span>
              <span className="flex-1 text-sm">{def.title}</span>
              <button
                type="button"
                role="switch"
                aria-checked={m.enabled}
                aria-label={`${def.title}${m.enabled ? '已啟用' : '已停用'}`}
                disabled={toggle.isPending}
                onClick={() => toggle.mutate({ key: m.key, enabled: !m.enabled }, { onError: (e) => toast(errorMessage(e)) })}
                className={`relative h-6 w-11 rounded-full transition-colors ${m.enabled ? 'bg-emerald-500' : 'bg-slate-300'}`}
              >
                <span className={`absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-all ${m.enabled ? 'left-[22px]' : 'left-0.5'}`} />
              </button>
            </li>
          )
        })}
      </ul>
      <p className="mt-1 text-xs text-slate-400">停用只會隱藏功能，不會刪除資料。</p>
    </section>
  )
}
