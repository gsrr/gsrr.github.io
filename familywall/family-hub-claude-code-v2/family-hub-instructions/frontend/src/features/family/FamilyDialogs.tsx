import { useEffect, useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, FormError, Input } from '@/components/ui/input'
import { errorMessage } from '@/services/api'
import type { Family } from '@/types'
import { useCreateFamily, useJoinFamily } from './hooks'

export function CreateFamilyDialog({
  open, onOpenChange, onCreated,
}: { open: boolean; onOpenChange: (o: boolean) => void; onCreated: (f: Family) => void }) {
  const create = useCreateFamily()
  const [name, setName] = useState('')
  const [touched, setTouched] = useState(false)
  useEffect(() => {
    if (open) {
      setName('')
      setTouched(false)
      create.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const error = !name.trim() ? '請輸入家庭名稱' : name.trim().length > 50 ? '最多 50 個字' : null
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (error) return
    create.mutate(name.trim(), {
      onSuccess: (f) => {
        onOpenChange(false)
        onCreated(f)
      },
    })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="建立家庭"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="create-family" disabled={create.isPending}>建立</Button>
        </>
      }
    >
      <form id="create-family" onSubmit={submit} className="space-y-3" noValidate>
        <Field label="家庭名稱" error={touched ? error : null}>
          {(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={50} autoFocus placeholder="例如：陳家" />}
        </Field>
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

export function JoinFamilyDialog({
  open, onOpenChange, onJoined,
}: { open: boolean; onOpenChange: (o: boolean) => void; onJoined: (f: Family) => void }) {
  const join = useJoinFamily()
  const [token, setToken] = useState('')
  useEffect(() => {
    if (open) {
      setToken('')
      join.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!token.trim()) return
    join.mutate(token.trim(), {
      onSuccess: (f) => {
        onOpenChange(false)
        onJoined(f)
      },
    })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="加入家庭"
      description="請輸入家庭管理員提供的邀請碼（24 小時內有效，只能使用一次）。"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="join-family" disabled={join.isPending || !token.trim()}>加入</Button>
        </>
      }
    >
      <form id="join-family" onSubmit={submit} className="space-y-3" noValidate>
        <Field label="邀請碼">
          {(p) => <Input {...p} value={token} onChange={(e) => setToken(e.target.value)} autoFocus autoComplete="off" autoCapitalize="none" spellCheck={false} />}
        </Field>
        <FormError message={join.isError ? errorMessage(join.error) : null} />
      </form>
    </Dialog>
  )
}
