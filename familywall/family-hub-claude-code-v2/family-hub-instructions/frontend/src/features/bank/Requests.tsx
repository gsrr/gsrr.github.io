import { ArrowDownLeft, ArrowUpRight, Check, Clock, HandCoins, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, FormError, Input } from '@/components/ui/input'
import { useToast } from '@/components/Toast'
import { errorMessage } from '@/services/api'
import type { AccountDetail, BankRequest, RequestKind, RequestStatus } from '@/types'
import { cn, newIdempotencyKey } from '@/utils/cn'
import { formatMoney, isValidAmount, parseCents } from '@/utils/money'
import { useCreateRequest, useRequestAction, type RequestAction } from './hooks'

export const STATUS_LABEL: Record<RequestStatus, string> = {
  pending_banker_confirmation: '等待銀行管理者確認',
  pending_depositor_confirmation: '等待存款人確認收到',
  completed: '已完成',
  rejected: '已拒絕',
  cancelled: '已取消',
}

const KIND_LABEL: Record<RequestKind, string> = { deposit: '存款', withdrawal: '提款' }

const dt = new Intl.DateTimeFormat('zh-TW', { timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })

// ---------------------------------------------------------------- new request (depositor)

export function RequestDialog({
  familyId, account, kind, onOpenChange,
}: { familyId: string; account: AccountDetail; kind: RequestKind | null; onOpenChange: (o: boolean) => void }) {
  const create = useCreateRequest(familyId, account.id)
  const [amount, setAmount] = useState('')
  const [memo, setMemo] = useState('')
  const [key, setKey] = useState(newIdempotencyKey)
  const [touched, setTouched] = useState(false)
  const open = kind !== null
  useEffect(() => {
    if (open) {
      setAmount('')
      setMemo('')
      setKey(newIdempotencyKey()) // one key per dialog session: double submits create one request
      setTouched(false)
      create.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, kind])
  const overAvailable = kind === 'withdrawal' && isValidAmount(amount) && parseCents(amount) > parseCents(account.available_balance)
  const error = !amount.trim() ? '請輸入金額' : !isValidAmount(amount) ? '請輸入大於 0 的金額，最多兩位小數' : overAvailable ? '超過可用餘額' : null

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (error || !kind) return
    create.mutate(
      { kind, amount: amount.trim(), idempotency_key: key, ...(memo.trim() ? { memo: memo.trim() } : {}) },
      { onSuccess: () => onOpenChange(false) },
    )
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={kind === 'withdrawal' ? '申請提款' : '申請存款'}
      description={
        kind === 'withdrawal'
          ? '送出後保留此金額；銀行管理者交付款項、你確認收到後才會扣款。'
          : '銀行管理者確認收到款項後才會入帳並開始計息。'
      }
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="request-form" disabled={create.isPending}>送出申請</Button>
        </>
      }
    >
      <form id="request-form" onSubmit={submit} className="space-y-4" noValidate>
        <Field label="金額（NT$）" error={touched || overAvailable ? error : null}>
          {(p) => <Input {...p} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} autoFocus placeholder="0" />}
        </Field>
        <Field label="備註（選填）">
          {(p) => <Input {...p} value={memo} onChange={(e) => setMemo(e.target.value)} maxLength={200} />}
        </Field>
        {kind === 'withdrawal' && (
          <p className="rounded-xl bg-slate-50 px-3 py-2 text-sm text-slate-600">
            可用餘額 <span className="font-medium tabular-nums">NT$ {formatMoney(account.available_balance)}</span>
          </p>
        )}
        <p className="text-xs text-slate-500">日期由系統記錄。這是家庭虛擬帳本，系統不會實際轉帳。</p>
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

// ---------------------------------------------------------------- request list (both roles)

export function RequestList({
  familyId, requests, showAccount = false, highlight, emptyText,
}: { familyId: string; requests: BankRequest[]; showAccount?: boolean; highlight?: string | null; emptyText?: string }) {
  const [rejecting, setRejecting] = useState<BankRequest | null>(null)
  if (requests.length === 0) {
    return emptyText ? <p className="rounded-2xl border border-dashed border-slate-300 py-6 text-center text-sm text-slate-500">{emptyText}</p> : null
  }
  return (
    <>
      <ul className="space-y-2" data-testid="request-list">
        {requests.map((r) => (
          <RequestRow key={r.id} familyId={familyId} req={r} showAccount={showAccount} highlight={highlight === r.id} onReject={() => setRejecting(r)} />
        ))}
      </ul>
      <RejectDialog familyId={familyId} req={rejecting} onOpenChange={(o) => !o && setRejecting(null)} />
    </>
  )
}

function RequestRow({
  familyId, req, showAccount, highlight, onReject,
}: { familyId: string; req: BankRequest; showAccount: boolean; highlight: boolean; onReject: () => void }) {
  const act = useRequestAction(familyId)
  const toast = useToast()
  const ref = useRef<HTMLLIElement>(null)
  useEffect(() => {
    if (highlight) ref.current?.scrollIntoView({ block: 'center' })
  }, [highlight])
  const open = req.status === 'pending_banker_confirmation' || req.status === 'pending_depositor_confirmation'
  const Icon = req.kind === 'deposit' ? ArrowDownLeft : ArrowUpRight
  const run = (action: RequestAction) =>
    act.mutate({ aid: req.account_id, rid: req.id, action }, { onError: (e) => toast(errorMessage(e)) })
  const confirmLabel = req.kind === 'deposit' ? '確認已收到款項' : '確認已交付款項'

  return (
    <li
      ref={ref}
      data-testid="request-row"
      data-status={req.status}
      className={cn(
        'rounded-2xl border p-3 shadow-card',
        open ? 'border-amber-300 bg-amber-50' : 'border-slate-200 bg-white/70 text-slate-600',
        highlight && 'ring-2 ring-sky-500',
      )}
    >
      <div className="flex flex-wrap items-start gap-2">
        <span className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-full', req.kind === 'deposit' ? 'bg-emerald-100 text-emerald-700' : 'bg-rose-100 text-rose-700')}>
          <Icon className="h-4 w-4" aria-hidden />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">
            {KIND_LABEL[req.kind]}申請 <span className="tabular-nums">NT$ {formatMoney(req.amount)}</span>
            {showAccount && <span className="font-normal text-slate-500"> · {req.account_name}</span>}
          </p>
          <p className="flex items-center gap-1 text-xs">
            {open && <Clock className="h-3 w-3" aria-hidden />}
            <span data-testid="request-status">{STATUS_LABEL[req.status]}</span>
            <span className="text-slate-400">· {dt.format(new Date(req.created_at))}</span>
          </p>
          {req.memo && <p className="mt-0.5 break-words text-xs text-slate-500">備註：{req.memo}</p>}
          {req.reject_reason && <p className="mt-0.5 break-words text-xs text-rose-700">拒絕原因：{req.reject_reason}</p>}
        </div>
      </div>
      {(req.actions.banker_confirm || req.actions.depositor_confirm || req.actions.reject || req.actions.cancel) && (
        <div className="mt-2 flex flex-wrap justify-end gap-2">
          {req.actions.cancel && (
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => run('cancel')}>
              <X className="h-4 w-4" /> 取消申請
            </Button>
          )}
          {req.actions.reject && (
            <Button size="sm" variant="outline" disabled={act.isPending} onClick={onReject}>
              <X className="h-4 w-4" /> 拒絕
            </Button>
          )}
          {req.actions.banker_confirm && (
            <Button size="sm" disabled={act.isPending} onClick={() => run('banker-confirm')}>
              <Check className="h-4 w-4" /> {confirmLabel}
            </Button>
          )}
          {req.actions.depositor_confirm && (
            <Button size="sm" disabled={act.isPending} onClick={() => run('depositor-confirm')}>
              <HandCoins className="h-4 w-4" /> 確認收到款項
            </Button>
          )}
        </div>
      )}
    </li>
  )
}

function RejectDialog({ familyId, req, onOpenChange }: { familyId: string; req: BankRequest | null; onOpenChange: (o: boolean) => void }) {
  const act = useRequestAction(familyId)
  const [reason, setReason] = useState('')
  const open = !!req
  useEffect(() => {
    if (open) {
      setReason('')
      act.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!req || !reason.trim()) return
    act.mutate({ aid: req.account_id, rid: req.id, action: 'reject', reason: reason.trim() }, { onSuccess: () => onOpenChange(false) })
  }
  const title = useMemo(() => (req ? `拒絕${KIND_LABEL[req.kind]}申請 NT$ ${formatMoney(req.amount)}` : ''), [req])
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description="拒絕後申請結束，保留金額會釋出，存款人會收到通知。"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="reject-form" variant="danger" disabled={!reason.trim() || act.isPending}>拒絕申請</Button>
        </>
      }
    >
      <form id="reject-form" onSubmit={submit} className="space-y-3">
        <Field label="原因">
          {(p) => <Input {...p} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} autoFocus />}
        </Field>
        <FormError message={act.isError ? errorMessage(act.error) : null} />
      </form>
    </Dialog>
  )
}
