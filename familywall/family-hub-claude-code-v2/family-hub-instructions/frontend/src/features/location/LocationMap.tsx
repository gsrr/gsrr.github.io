import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef } from 'react'
import type { LocationMember, LocationSettings } from '@/types'

const TAIPEI: L.LatLngTuple = [25.033, 121.5654]

/**
 * Leaflet map with an OpenStreetMap-compatible tile provider from the server settings.
 * Markers are vector circles (no image assets); the translucent circle is the reported accuracy.
 * Attribution is always shown (required by the tile provider's terms).
 */
export function LocationMap({ members, settings }: { members: LocationMember[]; settings: LocationSettings }) {
  const el = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const layer = useRef<L.LayerGroup | null>(null)
  const fitted = useRef(false)

  useEffect(() => {
    if (!el.current) return
    const m = L.map(el.current, { zoomControl: true, attributionControl: true }).setView(TAIPEI, 12)
    L.tileLayer(settings.tile_url, { attribution: settings.tile_attribution, maxZoom: 19 }).addTo(m)
    layer.current = L.layerGroup().addTo(m)
    map.current = m
    return () => {
      m.remove()
      map.current = null
      fitted.current = false
    }
  }, [settings.tile_url, settings.tile_attribution])

  useEffect(() => {
    const m = map.current
    const g = layer.current
    if (!m || !g) return
    g.clearLayers()
    const points: L.LatLngTuple[] = []
    for (const p of members) {
      if (!p.location) continue
      const ll: L.LatLngTuple = [p.location.latitude, p.location.longitude]
      points.push(ll)
      const color = p.location.stale ? '#64748b' : p.is_me ? '#2563eb' : '#e11d48'
      L.circle(ll, { radius: p.location.accuracy, color, weight: 1, fillOpacity: 0.12 }).addTo(g)
      L.circleMarker(ll, { radius: 8, color: '#ffffff', weight: 2, fillColor: color, fillOpacity: 1 })
        .bindTooltip(`${p.display_name}${p.location.stale ? '（可能已過期）' : ''}`, { permanent: true, direction: 'top', offset: [0, -8] })
        .addTo(g)
    }
    if (points.length && !fitted.current) {
      m.fitBounds(L.latLngBounds(points).pad(0.3), { maxZoom: 16 })
      fitted.current = true
    }
  }, [members])

  return (
    <div
      ref={el}
      className="h-64 w-full overflow-hidden rounded-2xl border border-black/10 shadow-card sm:h-80"
      role="region"
      aria-label="家庭成員最後回報位置地圖"
      data-testid="location-map"
    />
  )
}
