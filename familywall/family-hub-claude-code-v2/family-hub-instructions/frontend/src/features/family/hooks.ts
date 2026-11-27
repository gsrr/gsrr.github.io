import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import type { Family, Invitation, ModuleInfo } from '@/types'

export const familyKeys = {
  all: ['families'] as const,
  one: (fid: string) => ['families', fid] as const,
  modules: (fid: string) => ['families', fid, 'modules'] as const,
  invitations: (fid: string) => ['families', fid, 'invitations'] as const,
}

export function useFamilies() {
  return useQuery({ queryKey: familyKeys.all, queryFn: () => api.get<Family[]>('/families') })
}

export function useFamily(fid: string) {
  return useQuery({ queryKey: familyKeys.one(fid), queryFn: () => api.get<Family>(`/families/${fid}`) })
}

export function useModules(fid: string) {
  return useQuery({
    queryKey: familyKeys.modules(fid),
    queryFn: () => api.get<ModuleInfo[]>(`/families/${fid}/modules`),
    enabled: !!fid,
  })
}

export function useInvitations(fid: string, enabled: boolean) {
  return useQuery({
    queryKey: familyKeys.invitations(fid),
    queryFn: () => api.get<Invitation[]>(`/families/${fid}/invitations`),
    enabled,
  })
}

function useInvalidateFamilies() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: familyKeys.all })
}

export function useCreateFamily() {
  const inv = useInvalidateFamilies()
  return useMutation({ mutationFn: (name: string) => api.post<Family>('/families', { name }), onSuccess: inv })
}

export function useJoinFamily() {
  const inv = useInvalidateFamilies()
  return useMutation({ mutationFn: (token: string) => api.post<Family>('/families/join', { token }), onSuccess: inv })
}

export function useRenameFamily(fid: string) {
  const inv = useInvalidateFamilies()
  return useMutation({ mutationFn: (name: string) => api.patch<Family>(`/families/${fid}`, { name }), onSuccess: inv })
}

export function useRemoveMember(fid: string) {
  const inv = useInvalidateFamilies()
  return useMutation({ mutationFn: (uid: string) => api.delete(`/families/${fid}/members/${uid}`), onSuccess: inv })
}

export function useLeaveFamily(fid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<void>(`/families/${fid}/leave`),
    onSuccess: () => {
      qc.removeQueries({ queryKey: familyKeys.one(fid) })
      return qc.invalidateQueries({ queryKey: familyKeys.all, exact: true })
    },
  })
}

export function useCreateInvitation(fid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.post<Invitation & { token: string }>(`/families/${fid}/invitations`),
    onSuccess: () => qc.invalidateQueries({ queryKey: familyKeys.invitations(fid) }),
  })
}

export function useRevokeInvitation(fid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (iid: string) => api.delete(`/families/${fid}/invitations/${iid}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: familyKeys.invitations(fid) }),
  })
}

export function useToggleModule(fid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { key: string; enabled: boolean }) => api.patch<ModuleInfo[]>(`/families/${fid}/modules`, body),
    onSuccess: (mods) => qc.setQueryData(familyKeys.modules(fid), mods),
  })
}
