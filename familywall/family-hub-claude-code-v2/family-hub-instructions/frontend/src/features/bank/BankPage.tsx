import { ChevronRight, Landmark, Plus, Wallet } from 'lucide-react'
import { useState } from 'react'
import { Link, Navigate, useParams } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { Avatar } from '@/components/Avatar'
import { CardGrid } from '@/components/CardGrid'
import { Empty, ErrorState, Loading } from '@/components/States'
import { Button } from '@/components/ui/button'
import { IconButton } from '@/components/ui/tooltip'
import { useFamily } from '@/features/family/hooks'
import type { Account } from '@/types'
import { formatMoney } from '@/utils/money'
import { CreateAccountDialog, CreateBankDialog } from './BankDialogs'
import { useAccounts, useBankState, useOpenRequests } from './hooks'
import { RequestList } from './Requests'

export function BankPage() {
  const { familyId = '' } = useParams()
  const family = useFamily(familyId)
  const state = useBankState(familyId)
  const bank = state.data?.bank
  const accounts = useAccounts(familyId, !!bank && bank.my_role !== 'none')
  const openRequests = useOpenRequests(familyId, !!bank && bank.my_role !== 'none')
  const [creatingBank, setCreatingBank] = useState(false)
  const [creatingAccount, setCreatingAccount] = useState(false)
  const isBanker = bank?.my_role === 'banker'

  let body
  if (state.isPending) body = <Loading />
  else if (state.isError) body = <ErrorState error={state.error} onRetry={() => state.refetch()} />
  else if (!bank) {
    body = (
      <Empty icon={<Landmark className="h-10 w-10" />} title="這個家庭還沒有開設家庭銀行">
        {state.data.can_create ? (
          <Button onClick={() => setCreatingBank(true)}>
            <Landmark className="h-4 w-4" /> 開設家庭銀行
          </Button>
        ) : (
          <p className="text-sm text-slate-500">請家庭管理員開設。</p>
        )}
      </Empty>
    )
  } else if (bank.my_role === 'none') {
    body = (
      <Empty icon={<Wallet className="h-10 w-10" />} title="你在家庭銀行中沒有帳戶">
        <p className="text-sm text-slate-500">如需開戶，請聯絡銀行管理者 {bank.banker.display_name}。</p>
      </Empty>
    )
  } else if (accounts.isPending) body = <Loading />
  else if (accounts.isError) body = <ErrorState error={accounts.error} onRetry={() => accounts.refetch()} />
  else if (!isBanker && accounts.data.length === 1) {
    return <Navigate to={`/families/${familyId}/bank/accounts/${accounts.data[0].id}`} replace />
  } else {
    body = (
      <>
        {isBanker && (
          <section className="mb-4 rounded-2xl border border-emerald-100 bg-emerald-50 p-4">
            <p className="text-xs text-emerald-800">管理中的總存款（{bank.account_count} 個帳戶）</p>
            <p className="mt-1 text-2xl font-semibold tabular-nums">NT$ {formatMoney(bank.total_balance ?? '0')}</p>
          </section>
        )}
        {(openRequests.data?.length ?? 0) > 0 && (
          <section className="mb-5" aria-labelledby="pending-title">
            <h2 id="pending-title" className="mb-2 text-sm font-medium text-slate-600">
              待處理申請（{openRequests.data!.length}）
            </h2>
            <RequestList familyId={familyId} requests={openRequests.data!} showAccount />
          </section>
        )}
        {accounts.data.length === 0 ? (
          <Empty icon={<Wallet className="h-10 w-10" />} title="還沒有帳戶">
            {isBanker && (
              <Button onClick={() => setCreatingAccount(true)}>
                <Plus className="h-4 w-4" /> 新增帳戶
              </Button>
            )}
          </Empty>
        ) : (
          <CardGrid>
            {accounts.data.map((a) => (
              <AccountCard key={a.id} familyId={familyId} account={a} />
            ))}
          </CardGrid>
        )}
      </>
    )
  }

  return (
    <>
      <AppHeader
        backTo={`/families/${familyId}`}
        title={bank?.name ?? '家庭銀行'}
        subtitle={family.data?.name}
        actions={
          isBanker && (
            <IconButton label="新增帳戶" onClick={() => setCreatingAccount(true)}>
              <Plus className="h-5 w-5" />
            </IconButton>
          )
        }
      />
      <Page>
        {bank && (
          <p className="mb-3 text-xs text-slate-500">
            虛擬記帳，不涉及真實金流 · 銀行管理者：{bank.banker.display_name}
          </p>
        )}
        {body}
      </Page>
      <CreateBankDialog familyId={familyId} open={creatingBank} onOpenChange={setCreatingBank} />
      {isBanker && <CreateAccountDialog familyId={familyId} open={creatingAccount} onOpenChange={setCreatingAccount} />}
    </>
  )
}

function AccountCard({ familyId, account }: { familyId: string; account: Account }) {
  return (
    <Link
      to={`/families/${familyId}/bank/accounts/${account.id}`}
      className="group flex h-40 flex-col overflow-hidden rounded-2xl border border-black/5 bg-white p-4 shadow-card transition hover:shadow-card-hover"
    >
      <span className="flex items-center gap-2">
        <Avatar id={account.owner?.id ?? account.id} name={account.display_name} />
        <span className="min-w-0 flex-1 truncate font-medium">{account.display_name}</span>
        {!account.owner && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">未綁定</span>}
      </span>
      <span className="mt-auto pt-4">
        <span className="block text-xl font-semibold tabular-nums">NT$ {formatMoney(account.balance)}</span>
        <span className="mt-0.5 flex items-center justify-between text-xs text-slate-500">
          年利率 {account.annual_rate}%
          <ChevronRight className="h-5 w-5 text-slate-400 transition group-hover:translate-x-0.5" aria-hidden />
        </span>
      </span>
    </Link>
  )
}
