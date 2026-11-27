import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Field, FormError, Input, Select } from '@/components/ui/input'
import { useFamily } from '@/features/family/hooks'
import { errorMessage } from '@/services/api'
import type { AccountDetail, Transaction } from '@/types'
import { cn, newIdempotencyKey } from '@/utils/cn'
import { formatDate, todayISO } from '@/utils/dates'
import { centsToString, formatMoney, isValidAmount, parseCents } from '@/utils/money'
import {
  useBindAccount, useCreateAccount, useCreateBank, useCreateRate, useCreateTransaction, useReverseTransaction,
  type NewTransaction,
} from './hooks'

const RATE_RE = /^\d{1,3}(\.\d{1,4})?$/
export function rateError(v: string): string | null {
  if (!RATE_RE.test(v.trim())) return '請輸入 0–100 的數字，最多四位小數'
  return Number(v) > 100 ? '利率不可超過 100%' : null
}

function useResetOnOpen(open: boolean, reset: () => void) {
  useEffect(() => {
    if (open) reset()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
}

// ---------------------------------------------------------------- bank

export function CreateBankDialog({ familyId, open, onOpenChange }: { familyId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateBank(familyId)
  const [name, setName] = useState('家庭銀行')
  const [confirmed, setConfirmed] = useState(false)
  useResetOnOpen(open, () => {
    setName('家庭銀行')
    setConfirmed(false)
    create.reset()
  })
  const error = !name.trim() ? '請輸入名稱' : null
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (error || !confirmed) return
    create.mutate(name.trim(), { onSuccess: () => onOpenChange(false) })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="開設家庭銀行"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="create-bank" disabled={!confirmed || !!error || create.isPending}>開設</Button>
        </>
      }
    >
      <form id="create-bank" onSubmit={submit} className="space-y-4" noValidate>
        <Field label="名稱" error={error}>
          {(p) => <Input {...p} value={name} onChange={(e) => setName(e.target.value)} maxLength={50} />}
        </Field>
        <label className="flex items-start gap-2 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
          <input type="checkbox" className="mt-0.5 h-4 w-4 accent-slate-800" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
          <span>我了解我將成為這個家庭唯一的銀行管理者，之後無法更換；家庭銀行只是虛擬記帳，不涉及真實金流。</span>
        </label>
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

// ---------------------------------------------------------------- account

const OTHER = '__other__'

export function CreateAccountDialog({ familyId, open, onOpenChange }: { familyId: string; open: boolean; onOpenChange: (o: boolean) => void }) {
  const family = useFamily(familyId)
  const create = useCreateAccount(familyId)
  const navigate = useNavigate()
  const [who, setWho] = useState('')
  const [label, setLabel] = useState('')
  const [rate, setRate] = useState('5')
  const [touched, setTouched] = useState(false)
  useResetOnOpen(open, () => {
    setWho('')
    setLabel('')
    setRate('5')
    setTouched(false)
    create.reset()
  })
  const errors = {
    who: !who ? '請選擇存款人' : who === OTHER && !label.trim() ? '請輸入存款人名稱' : null,
    rate: rateError(rate),
  }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (errors.who || errors.rate) return
    create.mutate(
      {
        ...(who === OTHER ? { depositor_label: label.trim() } : { owner_id: who }),
        annual_rate: rate.trim(),
      },
      {
        onSuccess: (acc) => {
          onOpenChange(false)
          navigate(`/families/${familyId}/bank/accounts/${acc.id}`)
        },
      },
    )
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="新增帳戶"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="create-account" disabled={create.isPending}>建立</Button>
        </>
      }
    >
      <form id="create-account" onSubmit={submit} className="space-y-4" noValidate>
        <Field label="存款人" error={touched ? errors.who : null}>
          {(p) => (
            <Select {...p} value={who} onChange={(e) => setWho(e.target.value)}>
              <option value="" disabled>選擇家庭成員</option>
              {family.data?.members.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
              ))}
              <option value={OTHER}>其他（尚無帳號，稍後綁定）</option>
            </Select>
          )}
        </Field>
        {who === OTHER && (
          <Field label="存款人名稱" error={touched ? errors.who : null}>
            {(p) => <Input {...p} value={label} onChange={(e) => setLabel(e.target.value)} maxLength={50} autoFocus />}
          </Field>
        )}
        <Field label="年利率（%）" error={touched ? errors.rate : null}>
          {(p) => <Input {...p} inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />}
        </Field>
        <p className="text-xs text-slate-500" data-testid="opening-note">
          幣別：新台幣（TWD）。開戶日期與時間由系統自動記錄，初始餘額為 0；之後的存款由存款人申請、經你確認後入帳。
        </p>
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

export function BindDialog({ familyId, account, open, onOpenChange }: { familyId: string; account: AccountDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const family = useFamily(familyId)
  const bind = useBindAccount(familyId, account.id)
  const [who, setWho] = useState('')
  useResetOnOpen(open, () => {
    setWho('')
    bind.reset()
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!who) return
    bind.mutate(who, { onSuccess: () => onOpenChange(false) })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="綁定家庭成員"
      description={`將「${account.display_name}」的帳戶綁定給家庭成員。綁定後無法更改，對方可以查看完整交易紀錄。`}
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="bind-account" disabled={!who || bind.isPending}>綁定</Button>
        </>
      }
    >
      <form id="bind-account" onSubmit={submit} className="space-y-3">
        <Field label="家庭成員">
          {(p) => (
            <Select {...p} value={who} onChange={(e) => setWho(e.target.value)}>
              <option value="" disabled>選擇成員</option>
              {family.data?.members.map((m) => (
                <option key={m.user_id} value={m.user_id}>{m.display_name}</option>
              ))}
            </Select>
          )}
        </Field>
        <FormError message={bind.isError ? errorMessage(bind.error) : null} />
      </form>
    </Dialog>
  )
}

export function RateDialog({ familyId, account, open, onOpenChange }: { familyId: string; account: AccountDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateRate(familyId, account.id)
  const [rate, setRate] = useState(account.annual_rate)
  useResetOnOpen(open, () => {
    setRate(account.annual_rate)
    create.reset()
  })
  const errors = { rate: rateError(rate) }
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (errors.rate) return
    // v0.6: rate changes take effect today and are never applied retroactively
    create.mutate({ annual_rate: rate.trim() }, { onSuccess: () => onOpenChange(false) })
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="調整年利率"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="rate-form" disabled={create.isPending}>儲存</Button>
        </>
      }
    >
      <form id="rate-form" onSubmit={submit} className="space-y-4" noValidate>
        <Field label="年利率（%）" error={errors.rate}>
          {(p) => <Input {...p} inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} autoFocus />}
        </Field>
        <p className="text-xs text-slate-500">新利率自今天（{formatDate(todayISO())}）起生效，不溯及既往；存款人會收到通知。</p>
        {account.rates.length > 0 && (
          <div>
            <p className="mb-1 text-xs font-medium text-slate-500">歷史紀錄</p>
            <ul className="max-h-32 space-y-0.5 overflow-y-auto text-xs text-slate-600">
              {account.rates.map((r) => (
                <li key={r.id} className="flex justify-between">
                  <span>{r.effective_date}</span>
                  <span className="tabular-nums">{r.annual_rate}%</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

// ---------------------------------------------------------------- transactions

const TX_TYPES: [NewTransaction['type'], string][] = [
  ['deposit', '存款'],
  ['withdrawal', '提款'],
  ['interest', '利息'],
]

function addDay(iso: string): string {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + 1)
  return d.toISOString().slice(0, 10)
}

/**
 * Banker's direct ledger entry. v0.6: only the types the server allows for this account
 * (deposit/withdrawal only for unbound accounts; interest only while automatic settlement is off),
 * and never inside a month whose interest is already settled.
 */
export function TransactionDialog({ familyId, account, open, onOpenChange }: { familyId: string; account: AccountDetail; open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateTransaction(familyId, account.id)
  const today = todayISO()
  const types = TX_TYPES.filter(([v]) => account.direct_entry_types.includes(v))
  const minDate = account.settled_through && addDay(account.settled_through) > account.opening_date ? addDay(account.settled_through) : account.opening_date
  const [type, setType] = useState<NewTransaction['type']>(types[0]?.[0] ?? 'deposit')
  const [amount, setAmount] = useState('')
  const [date, setDate] = useState(today)
  const [memo, setMemo] = useState('')
  const [key, setKey] = useState(newIdempotencyKey)
  const [touched, setTouched] = useState(false)
  useResetOnOpen(open, () => {
    setType(types[0]?.[0] ?? 'deposit')
    setAmount('')
    setDate(todayISO())
    setMemo('')
    setKey(newIdempotencyKey()) // one key per dialog session: double-submits are de-duplicated server-side
    setTouched(false)
    create.reset()
  })

  const preview = useMemo(() => {
    if (!isValidAmount(amount)) return null
    const delta = parseCents(amount) * (type === 'withdrawal' ? -1n : 1n)
    return centsToString(parseCents(account.balance) + delta)
  }, [amount, type, account.balance])

  const errors = {
    amount: !amount.trim() ? '請輸入金額' : !isValidAmount(amount) ? '請輸入大於 0 的金額，最多兩位小數' : null,
    date: !date ? '請選擇日期' : date > today ? '不可晚於今天' : date < account.opening_date ? '不可早於開戶日期' : date < minDate ? '此月份已結算利息，不能補登' : null,
    memo: memo.length > 200 ? '最多 200 字' : null,
  }
  const negative = preview !== null && parseCents(preview) < 0n

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setTouched(true)
    if (errors.amount || errors.date || errors.memo || negative) return
    create.mutate(
      {
        type,
        amount: amount.trim(),
        idempotency_key: key,
        ...(date !== today ? { effective_date: date } : {}),
        ...(memo.trim() ? { memo: memo.trim() } : {}),
      },
      { onSuccess: () => onOpenChange(false) },
    )
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={account.owner ? '新增利息' : 'Banker 代記交易'}
      description={account.owner ? account.display_name : `（未綁定帳號，由銀行管理者直接記錄）`}
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" form="tx-form" disabled={create.isPending}>記帳</Button>
        </>
      }
    >
      <form id="tx-form" onSubmit={submit} className="space-y-4" noValidate>
        <fieldset>
          <legend className="sr-only">交易類型</legend>
          <div className="grid grid-flow-col gap-1 rounded-lg bg-slate-100 p-1">
            {types.map(([v, label]) => (
              <label
                key={v}
                className={cn(
                  'relative cursor-pointer rounded-md py-1.5 text-center text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-slate-400',
                  type === v ? 'bg-white font-medium shadow-sm' : 'text-slate-600',
                )}
              >
                <input type="radio" name="tx-type" className="sr-only" checked={type === v} onChange={() => setType(v)} />
                {label}
              </label>
            ))}
          </div>
        </fieldset>
        <Field label="金額（NT$）" error={touched ? errors.amount : null}>
          {(p) => <Input {...p} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} autoFocus placeholder="0" />}
        </Field>
        <Field label="日期" error={errors.date}>
          {(p) => <Input {...p} type="date" min={minDate} max={today} value={date} onChange={(e) => setDate(e.target.value)} />}
        </Field>
        <Field label="備註（選填）" error={errors.memo}>
          {(p) => <Input {...p} value={memo} onChange={(e) => setMemo(e.target.value)} maxLength={200} />}
        </Field>
        <div className={cn('flex justify-between rounded-xl px-3 py-2 text-sm', negative ? 'bg-red-50 text-red-700' : 'bg-slate-50 text-slate-600')}>
          <span>交易後餘額</span>
          <span className="font-medium tabular-nums" data-testid="balance-preview">
            NT$ {formatMoney(preview ?? account.balance)}
          </span>
        </div>
        {negative && <p className="text-xs text-red-600" role="alert">餘額不足，不可透支</p>}
        <FormError message={create.isError ? errorMessage(create.error) : null} />
      </form>
    </Dialog>
  )
}

export function ReverseDialog({ familyId, accountId, tx, onOpenChange }: { familyId: string; accountId: string; tx: Transaction | null; onOpenChange: (o: boolean) => void }) {
  const reverse = useReverseTransaction(familyId, accountId)
  const [reason, setReason] = useState('')
  useResetOnOpen(!!tx, () => {
    setReason('')
    reverse.reset()
  })
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!tx || !reason.trim()) return
    reverse.mutate({ txId: tx.id, reason: reason.trim() }, { onSuccess: () => onOpenChange(false) })
  }
  return (
    <Dialog
      open={!!tx}
      onOpenChange={onOpenChange}
      title="沖正交易"
      description={tx ? `將新增一筆 NT$ ${formatMoney(centsToString(-parseCents(tx.signed_amount)), { sign: true })} 的沖正紀錄，原交易仍會保留。每筆交易只能沖正一次。` : undefined}
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)}>取消</Button>
          <Button type="submit" variant="danger" form="reverse-form" disabled={!reason.trim() || reverse.isPending}>沖正</Button>
        </>
      }
    >
      <form id="reverse-form" onSubmit={submit} className="space-y-3">
        <Field label="原因">
          {(p) => <Input {...p} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={200} autoFocus placeholder="例如：金額輸入錯誤" />}
        </Field>
        <FormError message={reverse.isError ? errorMessage(reverse.error) : null} />
      </form>
    </Dialog>
  )
}
