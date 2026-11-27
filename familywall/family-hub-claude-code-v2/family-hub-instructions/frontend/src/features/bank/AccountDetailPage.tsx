import { ArrowDownLeft, ArrowUpRight, Link2, Pencil, Plus, Sparkles, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { ErrorState, Loading } from '@/components/States'
import { Button } from '@/components/ui/button'
import { IconButton, Tooltip } from '@/components/ui/tooltip'
import type { RequestKind, Transaction, TxType } from '@/types'
import { cn } from '@/utils/cn'
import { formatDate } from '@/utils/dates'
import { formatMoney, parseCents } from '@/utils/money'
import { BindDialog, RateDialog, ReverseDialog, TransactionDialog } from './BankDialogs'
import { useAccount, useAccountRequests, useTransactions } from './hooks'
import { RequestDialog, RequestList } from './Requests'

const TX_META: Record<TxType, { label: string; icon: typeof Plus; tone: string }> = {
  deposit: { label: '存款', icon: ArrowDownLeft, tone: 'bg-emerald-100 text-emerald-700' },
  withdrawal: { label: '提款', icon: ArrowUpRight, tone: 'bg-rose-100 text-rose-700' },
  interest: { label: '利息', icon: Sparkles, tone: 'bg-amber-100 text-amber-700' },
  reversal: { label: '沖正', icon: Undo2, tone: 'bg-slate-200 text-slate-700' },
}

export function AccountDetailPage() {
  const { familyId = '', accountId = '' } = useParams()
  const [params] = useSearchParams()
  const account = useAccount(familyId, accountId)
  const txs = useTransactions(familyId, accountId)
  const requests = useAccountRequests(familyId, accountId)
  const [adding, setAdding] = useState(false)
  const [rating, setRating] = useState(false)
  const [binding, setBinding] = useState(false)
  const [reversing, setReversing] = useState<Transaction | null>(null)
  const [requesting, setRequesting] = useState<RequestKind | null>(null)

  if (account.isPending) return <Loading />
  if (account.isError) return <ErrorState error={account.error} onRetry={() => account.refetch()} />
  const a = account.data
  const canWrite = a.can_write
  const directTypes = a.direct_entry_types
  const items = txs.data?.pages.flatMap((p) => p.items) ?? []
  const allRequests = requests.data ?? []
  const openRequests = allRequests.filter((r) => r.status.startsWith('pending'))
  const closedRequests = allRequests.filter((r) => r.status === 'rejected' || r.status === 'cancelled')
  const reserved = parseCents(a.reserved_amount) > 0n

  return (
    <>
      <AppHeader
        backTo={`/families/${familyId}/bank`}
        title={a.display_name}
        subtitle="家庭銀行帳戶"
        actions={
          canWrite &&
          directTypes.length > 0 && (
            <IconButton label={a.owner ? '新增利息' : '代記交易'} onClick={() => setAdding(true)}>
              <Plus className="h-5 w-5" />
            </IconButton>
          )
        }
      />
      <Page>
        <section className="rounded-2xl border border-emerald-200 bg-emerald-100/80 p-4 shadow-card">
          <p className="text-xs text-emerald-900">帳面餘額</p>
          <p className="mt-1 text-3xl font-semibold tabular-nums" data-testid="account-balance">
            NT$ {formatMoney(a.balance)}
          </p>
          {(reserved || a.is_depositor) && (
            <p className="mt-1 text-sm text-emerald-900" data-testid="available-balance">
              可用餘額 <span className="font-semibold tabular-nums">NT$ {formatMoney(a.available_balance)}</span>
              {reserved && <span className="text-xs"> （待處理提款保留 NT$ {formatMoney(a.reserved_amount)}）</span>}
            </p>
          )}
          {a.can_request && (
            <div className="mt-3 flex flex-wrap gap-2">
              <Button size="sm" onClick={() => setRequesting('deposit')}>
                <ArrowDownLeft className="h-4 w-4" /> 存款
              </Button>
              <Button size="sm" variant="outline" onClick={() => setRequesting('withdrawal')}>
                <ArrowUpRight className="h-4 w-4" /> 提款
              </Button>
            </div>
          )}
          <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-3">
            <div>
              <dt className="text-xs text-slate-500">年利率</dt>
              <dd className="flex items-center gap-1 font-medium">
                {a.annual_rate}%
                {canWrite && (
                  <IconButton label="調整年利率" size="sm" className="h-7 w-7" onClick={() => setRating(true)}>
                    <Pencil className="h-3.5 w-3.5" />
                  </IconButton>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">累計利息</dt>
              <dd className="font-medium tabular-nums">NT$ {formatMoney(a.cumulative_interest)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">開戶日期</dt>
              <dd className="font-medium">{formatDate(a.opening_date)}</dd>
            </div>
          </dl>
          {a.balance_series.length >= 2 && <Sparkline points={a.balance_series} />}
          <p className="mt-2 text-xs text-emerald-900/80" data-testid="interest-mode">
            {a.auto_interest
              ? `利息依每日餘額計算，每月 1 日自動入帳${a.settled_through ? `（已結算至 ${formatDate(a.settled_through)}）` : ''}`
              : '利息由銀行管理者手動入帳（每月自動結算尚未啟用）'}
          </p>
          {canWrite && !a.owner && (
            <Button variant="outline" size="sm" className="mt-3" onClick={() => setBinding(true)}>
              <Link2 className="h-4 w-4" /> 綁定家庭成員
            </Button>
          )}
        </section>

        <h2 className="mb-2 mt-6 text-sm font-medium text-slate-500">待處理申請</h2>
        {requests.isError ? (
          <ErrorState error={requests.error} onRetry={() => requests.refetch()} />
        ) : (
          <RequestList
            familyId={familyId}
            requests={openRequests}
            highlight={params.get('request')}
            emptyText={requests.isPending ? '載入中…' : '沒有待處理的申請'}
          />
        )}

        <h2 className="mb-2 mt-6 text-sm font-medium text-slate-500">交易紀錄（已完成）</h2>
        {txs.isPending ? (
          <Loading />
        ) : txs.isError ? (
          <ErrorState error={txs.error} onRetry={() => txs.refetch()} />
        ) : items.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-slate-300 py-10 text-center text-sm text-slate-500">尚無交易</p>
        ) : (
          <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200 bg-white">
            {items.map((t) => (
              <TxRow key={t.id} tx={t} canReverse={canWrite && t.type !== 'reversal' && !t.reversed_by} onReverse={() => setReversing(t)} />
            ))}
          </ul>
        )}
        {txs.hasNextPage && (
          <div className="mt-3 flex justify-center">
            <Button variant="outline" size="sm" onClick={() => txs.fetchNextPage()} disabled={txs.isFetchingNextPage}>
              載入更多
            </Button>
          </div>
        )}
        {closedRequests.length > 0 && (
          <details className="mt-6">
            <summary className="cursor-pointer text-sm text-slate-500">已取消或拒絕的申請（{closedRequests.length}）</summary>
            <div className="mt-2">
              <RequestList familyId={familyId} requests={closedRequests} highlight={params.get('request')} />
            </div>
          </details>
        )}
      </Page>
      {a.can_request && <RequestDialog familyId={familyId} account={a} kind={requesting} onOpenChange={(o) => !o && setRequesting(null)} />}
      {canWrite && (
        <>
          {directTypes.length > 0 && <TransactionDialog familyId={familyId} account={a} open={adding} onOpenChange={setAdding} />}
          <RateDialog familyId={familyId} account={a} open={rating} onOpenChange={setRating} />
          <BindDialog familyId={familyId} account={a} open={binding} onOpenChange={setBinding} />
          <ReverseDialog familyId={familyId} accountId={a.id} tx={reversing} onOpenChange={(o) => !o && setReversing(null)} />
        </>
      )}
    </>
  )
}

function TxRow({ tx, canReverse, onReverse }: { tx: Transaction; canReverse: boolean; onReverse: () => void }) {
  const meta = TX_META[tx.type]
  const Icon = meta.icon
  const positive = parseCents(tx.signed_amount) > 0n
  return (
    <li className={cn('flex items-center gap-2 px-2 py-2.5 xs:gap-3 xs:px-3', tx.reversed_by && 'opacity-60')}>
      <span className={cn('flex h-9 w-9 shrink-0 items-center justify-center rounded-full', meta.tone)}>
        <Icon className="h-4 w-4" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        <p className="flex items-center gap-1.5 text-sm font-medium">
          {meta.label}
          {tx.reversed_by && <span className="rounded bg-slate-100 px-1 text-[11px] font-normal text-slate-500">已沖正</span>}
        </p>
        <p className="line-clamp-2 break-words text-xs text-slate-500">
          {formatDate(tx.effective_date)}
          {tx.memo ? ` · ${tx.memo}` : ''}
        </p>
      </div>
      <div className="shrink-0 text-right">
        <p className={cn('text-sm font-semibold tabular-nums', positive ? 'text-emerald-700' : 'text-rose-700')}>
          {formatMoney(tx.signed_amount, { sign: true })}
        </p>
        <p className="text-xs tabular-nums text-slate-500">
          <span className="sr-only">交易後餘額 </span>
          {formatMoney(tx.balance_after)}
        </p>
      </div>
      {canReverse ? (
        <IconButton label="沖正此交易" size="sm" onClick={onReverse}>
          <Undo2 className="h-4 w-4" />
        </IconButton>
      ) : (
        <span className="w-8" aria-hidden />
      )}
    </li>
  )
}

/** Tiny balance chart derived from the real ledger (end-of-day balances). */
function Sparkline({ points }: { points: { date: string; balance: string }[] }) {
  const W = 300
  const H = 56
  const values = points.map((p) => Number(parseCents(p.balance))) // display only; integer cents
  const max = Math.max(...values)
  const min = Math.min(0, ...values)
  const span = max - min || 1
  const xy = values.map((v, i) => [(i / (values.length - 1)) * W, H - 4 - ((v - min) / span) * (H - 8)] as const)
  const d = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ')
  const first = points[0]
  const last = points[points.length - 1]
  return (
    <Tooltip label={`${formatDate(first.date)} → ${formatDate(last.date)}`}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="mt-3 h-14 w-full text-emerald-600"
        role="img"
        aria-label={`餘額走勢：${formatDate(first.date)} NT$ ${formatMoney(first.balance)} 至 ${formatDate(last.date)} NT$ ${formatMoney(last.balance)}`}
        preserveAspectRatio="none"
      >
        <path d={`${d} L${W},${H} L0,${H} Z`} className="fill-emerald-200/50" />
        <path d={d} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" />
      </svg>
    </Tooltip>
  )
}
