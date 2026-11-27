import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useMatch } from 'react-router-dom'
import { useModules } from '@/features/family/hooks'
import { locationKeys, uploadFix, useLocations } from './hooks'
import { LocationReporter, type ReporterStatus } from './reporter'

const StatusContext = createContext<ReporterStatus>('idle')

export function useReporterStatus() {
  return useContext(StatusContext)
}

export function isSecureLocationContext(): boolean {
  return typeof window !== 'undefined' && window.isSecureContext === true
}

/**
 * Runs the location reporter for the ACTIVE family only (the family in the current URL), and only
 * while the user has sharing turned on for it. Leaving the family's pages, switching family,
 * logging out (this provider lives inside the authenticated layout) or turning sharing off all
 * unmount/stop the watcher and its timer.
 */
export function LocationSharingProvider({ children }: { children: ReactNode }) {
  const match = useMatch('/families/:familyId/*')
  const familyId = match?.params.familyId ?? ''
  const modules = useModules(familyId)
  const moduleOn = !!familyId && !!modules.data?.some((m) => m.key === 'location' && m.enabled)
  // no polling here: the location page polls; this only needs the caller's own sharing state
  const overview = useLocations(familyId, moduleOn, false)
  const sharing = moduleOn && !!overview.data?.my_sharing
  const settings = overview.data?.settings
  const qc = useQueryClient()
  const [status, setStatus] = useState<ReporterStatus>('idle')

  useEffect(() => {
    if (!familyId || !sharing || !settings) {
      setStatus('idle')
      return
    }
    if (!isSecureLocationContext()) {
      setStatus('insecure')
      return
    }
    const reporter = new LocationReporter(typeof navigator !== 'undefined' ? navigator.geolocation : undefined, {
      intervalMs: settings.update_interval_seconds * 1000,
      thresholdMeters: settings.movement_threshold_meters,
      upload: async (fix) => {
        const r = await uploadFix(familyId, fix)
        if (r === 'ok') void qc.invalidateQueries({ queryKey: locationKeys.family(familyId) })
        if (r === 'stopped') void qc.invalidateQueries({ queryKey: locationKeys.family(familyId) })
        return r
      },
      onStatus: setStatus,
      doc: document,
    })
    reporter.start()
    return () => reporter.stop()
  }, [familyId, sharing, settings?.update_interval_seconds, settings?.movement_threshold_meters, qc]) // eslint-disable-line react-hooks/exhaustive-deps

  return <StatusContext.Provider value={status}>{children}</StatusContext.Provider>
}
