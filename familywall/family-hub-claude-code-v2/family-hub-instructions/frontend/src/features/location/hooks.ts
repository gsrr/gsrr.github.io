import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '@/services/api'
import type { LocationOverview } from '@/types'
import type { Fix, UploadResult } from './reporter'

export const locationKeys = {
  family: (fid: string) => ['families', fid, 'locations'] as const,
}

/** Polls while mounted (interval from the server settings, 30–60 s by default). */
export function useLocations(fid: string, enabled = true, poll = true) {
  return useQuery({
    queryKey: locationKeys.family(fid),
    queryFn: () => api.get<LocationOverview>(`/families/${fid}/locations`),
    enabled: enabled && !!fid,
    refetchInterval: (q) => (poll ? (q.state.data?.settings.poll_seconds ?? 45) * 1000 : false),
    refetchIntervalInBackground: false,
  })
}

export function useSetSharing(fid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (enabled: boolean) => api.put<{ enabled: boolean }>(`/families/${fid}/location/sharing`, { enabled }),
    onSettled: () => qc.invalidateQueries({ queryKey: locationKeys.family(fid) }),
  })
}

export async function uploadFix(fid: string, fix: Fix): Promise<UploadResult> {
  try {
    await api.put(`/families/${fid}/location/me`, {
      latitude: fix.latitude,
      longitude: fix.longitude,
      accuracy: fix.accuracy,
      captured_at: new Date(fix.capturedAt).toISOString(),
    })
    return 'ok'
  } catch (e) {
    if (e instanceof ApiError) {
      if (e.code === 'sharing_disabled' || e.status === 401 || e.status === 404 || e.code === 'module_disabled') return 'stopped'
      if (e.code === 'stale_update' || e.code === 'too_frequent' || e.code === 'capture_too_old') return 'stale'
    }
    return 'retry'
  }
}
