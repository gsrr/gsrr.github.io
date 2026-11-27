import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { familyKeys } from '@/features/family/hooks'
import { api } from '@/services/api'
import type { Note, NoteFilters, NotePatch } from '@/types'
import { todayISO } from '@/utils/dates'
import { applyNotePatch } from '@/utils/recurrence'
import { filtersToQuery, sortNotes } from './meta'

export const noteKeys = {
  family: (fid: string) => ['notes', fid] as const,
  list: (fid: string, f: NoteFilters) => ['notes', fid, filtersToQuery(f)] as const,
}

export function useNotes(fid: string, filters: NoteFilters) {
  return useQuery({
    queryKey: noteKeys.list(fid, filters),
    queryFn: () => api.get<Note[]>(`/families/${fid}/notes`, filtersToQuery(filters)),
    placeholderData: (prev) => prev,
  })
}

function useRefreshNotes(fid: string) {
  const qc = useQueryClient()
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: noteKeys.family(fid) }),
      qc.invalidateQueries({ queryKey: familyKeys.modules(fid) }),
    ])
}

export function useCreateNote(fid: string) {
  const refresh = useRefreshNotes(fid)
  return useMutation({
    mutationFn: (body: { title: string; content: string }) => api.post<Note>(`/families/${fid}/notes`, body),
    onSuccess: refresh,
  })
}

/** PATCH with optimistic UI and rollback on failure. */
export function useUpdateNote(fid: string) {
  const qc = useQueryClient()
  const refresh = useRefreshNotes(fid)
  return useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: NotePatch }) => api.patch<Note>(`/families/${fid}/notes/${id}`, patch),
    onMutate: async ({ id, patch }) => {
      await qc.cancelQueries({ queryKey: noteKeys.family(fid) })
      const snapshot = qc.getQueriesData<Note[]>({ queryKey: noteKeys.family(fid) })
      const today = todayISO()
      qc.setQueriesData<Note[]>({ queryKey: noteKeys.family(fid) }, (old) =>
        old ? sortNotes(old.map((n) => (n.id === id ? applyNotePatch(n, patch, today) : n))) : old,
      )
      return { snapshot }
    },
    onError: (_e, _v, ctx) => {
      ctx?.snapshot.forEach(([key, data]) => qc.setQueryData<Note[]>(key, data))
    },
    onSettled: refresh,
  })
}

export function useDeleteNote(fid: string) {
  const refresh = useRefreshNotes(fid)
  return useMutation({
    mutationFn: (id: string) => api.delete(`/families/${fid}/notes/${id}`),
    onSuccess: refresh,
  })
}
