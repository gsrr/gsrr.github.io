import { LogOut, UserRound } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Avatar } from '@/components/Avatar'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Field, FormError, Input } from '@/components/ui/input'
import { Tooltip } from '@/components/ui/tooltip'
import { errorMessage } from '@/services/api'
import { useLogout, useMe, useUpdateMe } from './useAuth'

export function AccountMenu() {
  const me = useMe().data
  const logout = useLogout()
  const navigate = useNavigate()
  const [editing, setEditing] = useState(false)
  if (!me) return null
  return (
    <>
      <DropdownMenu>
        <Tooltip label="帳號">
          <DropdownMenuTrigger className="ml-1 rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-slate-400" aria-label="帳號選單">
            <Avatar id={me.id} name={me.display_name} />
          </DropdownMenuTrigger>
        </Tooltip>
        <DropdownMenuContent>
          <DropdownMenuLabel>
            <span className="block font-medium text-slate-800">{me.display_name}</span>@{me.username}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setEditing(true)}>
            <UserRound className="h-4 w-4" /> 帳號設定
          </DropdownMenuItem>
          <DropdownMenuItem danger onSelect={() => logout.mutate(undefined, { onSettled: () => navigate('/login', { replace: true }) })}>
            <LogOut className="h-4 w-4" /> 登出
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <AccountDialog open={editing} onOpenChange={setEditing} current={me.display_name} />
    </>
  )
}

function AccountDialog({ open, onOpenChange, current }: { open: boolean; onOpenChange: (o: boolean) => void; current: string }) {
  const update = useUpdateMe()
  const [name, setName] = useState(current)
  useEffect(() => {
    if (open) {
      setName(current)
      update.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const trimmed = name.trim()
  const error = !trimmed ? '請輸入顯示名稱' : trimmed.length > 50 ? '最多 50 個字' : null
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (error) return
    update.mutate(trimmed, { onSuccess: () => onOpenChange(false) })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="帳號設定"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="account-form" disabled={!!error || update.isPending}>儲存</Button>
        </>
      }
    >
      <form id="account-form" onSubmit={submit} className="space-y-3">
        <Field label="顯示名稱" error={error}>
          {(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={50} autoFocus />}
        </Field>
        <FormError message={update.isError ? errorMessage(update.error) : null} />
      </form>
    </Dialog>
  )
}
