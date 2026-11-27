import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { familyKeys } from '@/features/family/hooks'
import { api } from '@/services/api'
import type { Account, AccountDetail, Bank, BankRequest, BankState, Rate, RequestKind, Transaction, TransactionPage } from '@/types'

export const bankKeys = {
  family: (fid: string) => ['bank', fid] as const,
  state: (fid: string) => ['bank', fid, 'state'] as const,
  accounts: (fid: string) => ['bank', fid, 'accounts'] as const,
  account: (fid: string, aid: string) => ['bank', fid, 'account', aid] as const,
  txs: (fid: string, aid: string) => ['bank', fid, 'account', aid, 'txs'] as const,
  requests: (fid: string) => ['bank', fid, 'requests'] as const,
  accountRequests: (fid: string, aid: string) => ['bank', fid, 'account', aid, 'requests'] as const,
}

const PAGE = 30

export function useBankState(fid: string) {
  return useQuery({ queryKey: bankKeys.state(fid), queryFn: () => api.get<BankState>(`/families/${fid}/bank`) })
}

export function useAccounts(fid: string, enabled = true) {
  return useQuery({
    queryKey: bankKeys.accounts(fid),
    queryFn: () => api.get<Account[]>(`/families/${fid}/bank/accounts`),
    enabled,
  })
}

export function useAccount(fid: string, aid: string) {
  return useQuery({
    queryKey: bankKeys.account(fid, aid),
    queryFn: () => api.get<AccountDetail>(`/families/${fid}/bank/accounts/${aid}`),
  })
}

export function useTransactions(fid: string, aid: string) {
  return useInfiniteQuery({
    queryKey: bankKeys.txs(fid, aid),
    queryFn: ({ pageParam }) =>
      api.get<TransactionPage>(`/families/${fid}/bank/accounts/${aid}/transactions`, { limit: PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + last.items.length : undefined),
  })
}

function useRefreshBank(fid: string) {
  const qc = useQueryClient()
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: bankKeys.family(fid) }),
      qc.invalidateQueries({ queryKey: familyKeys.modules(fid) }),
    ])
}

export function useCreateBank(fid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (name: string) => api.post<Bank>(`/families/${fid}/bank`, { name, confirm: true }),
    onSuccess: refresh,
  })
}

export interface NewAccount {
  owner_id?: string
  depositor_label?: string
  annual_rate: string
}

export function useCreateAccount(fid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (body: NewAccount) => api.post<AccountDetail>(`/families/${fid}/bank/accounts`, body),
    onSuccess: refresh,
  })
}

export function useBindAccount(fid: string, aid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (user_id: string) => api.post<AccountDetail>(`/families/${fid}/bank/accounts/${aid}/bind`, { user_id }),
    onSuccess: refresh,
  })
}

export function useCreateRate(fid: string, aid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (body: { annual_rate: string; effective_date?: string }) =>
      api.post<Rate[]>(`/families/${fid}/bank/accounts/${aid}/rates`, body),
    onSuccess: refresh,
  })
}

export interface NewTransaction {
  type: 'deposit' | 'withdrawal' | 'interest'
  amount: string
  effective_date?: string
  memo?: string
  idempotency_key: string
}

export function useCreateTransaction(fid: string, aid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (body: NewTransaction) => api.post<Transaction>(`/families/${fid}/bank/accounts/${aid}/transactions`, body),
    onSuccess: refresh,
  })
}

export function useReverseTransaction(fid: string, aid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: ({ txId, reason }: { txId: string; reason: string }) =>
      api.post<Transaction>(`/families/${fid}/bank/accounts/${aid}/transactions/${txId}/reverse`, { reason }),
    onSuccess: refresh,
  })
}

// ---------------------------------------------------------------- v0.6 deposit / withdrawal requests

/** Open requests across the bank (banker: all accounts; depositor: own accounts). */
export function useOpenRequests(fid: string, enabled = true) {
  return useQuery({
    queryKey: bankKeys.requests(fid),
    queryFn: () => api.get<BankRequest[]>(`/families/${fid}/bank/requests`, { status: 'open' }),
    enabled,
  })
}

export function useAccountRequests(fid: string, aid: string) {
  return useQuery({
    queryKey: bankKeys.accountRequests(fid, aid),
    queryFn: () => api.get<BankRequest[]>(`/families/${fid}/bank/accounts/${aid}/requests`, { status: 'all' }),
  })
}

export function useCreateRequest(fid: string, aid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: (body: { kind: RequestKind; amount: string; memo?: string; idempotency_key: string }) =>
      api.post<BankRequest>(`/families/${fid}/bank/accounts/${aid}/requests`, body),
    onSuccess: refresh,
  })
}

export type RequestAction = 'banker-confirm' | 'depositor-confirm' | 'cancel' | 'reject'

/** State changes are performed by the server; the client only names the action. */
export function useRequestAction(fid: string) {
  const refresh = useRefreshBank(fid)
  return useMutation({
    mutationFn: ({ aid, rid, action, reason }: { aid: string; rid: string; action: RequestAction; reason?: string }) =>
      api.post<BankRequest>(`/families/${fid}/bank/accounts/${aid}/requests/${rid}/${action}`, action === 'reject' ? { reason } : undefined),
    onSettled: refresh,
  })
}
