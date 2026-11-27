import { useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Clock, LocateFixed, MapPin, MapPinOff, Radio } from 'lucide-react'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { AppHeader, Page } from '@/components/AppHeader'
import { Avatar } from '@/components/Avatar'
import { ErrorState, Loading } from '@/components/States'
import { Button } from '@/components/ui/button'
import { FormError } from '@/components/ui/input'
import { useFamily } from '@/features/family/hooks'
import { errorMessage } from '@/services/api'
import type { LocationMember } from '@/types'
import { cn } from '@/utils/cn'
import { locationKeys, uploadFix, useLocations, useSetSharing } from './hooks'
import { LocationMap } from './LocationMap'
import { isSecureLocationContext, useReporterStatus } from './LocationSharingProvider'
import type { ReporterStatus } from './reporter'

const dt = new Intl.DateTimeFormat('zh-TW', {
  timeZone: 'Asia/Taipei', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
})

export function formatTime(iso: string): string {
  return dt.format(new Date(iso))
}

const STATUS_TEXT: Record<ReporterStatus, string> = {
  idle: '',
  locating: '正在取得位置…',
  active: '分享中：此頁面開啟時會定期回報位置',
  denied: '瀏覽器拒絕了定位權限，請在瀏覽器設定中允許後重新開啟分享',
  unavailable: '目前無法取得位置（訊號不足或定位服務關閉）',
  error: '位置回報失敗，稍後會自動重試',
  unsupported: '此瀏覽器不支援定位',
  insecure: '定位需要 HTTPS 安全連線，目前的網址無法使用定位',
}

/** Ask the browser once (inside the click handler, so the permission prompt is user-initiated). */
function currentPosition(): Promise<GeolocationPosition> {
  return new Promise((resolve, reject) =>
    navigator.geolocation.getCurrentPosition(resolve, reject, { enableHighAccuracy: true, maximumAge: 0, timeout: 30_000 }),
  )
}

export function LocationPage() {
  const { familyId = '' } = useParams()
  const family = useFamily(familyId)
  const data = useLocations(familyId)
  const setSharing = useSetSharing(familyId)
  const status = useReporterStatus()
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)

  if (data.isPending) return <Loading />
  if (data.isError) return <ErrorState error={data.error} onRetry={() => data.refetch()} />
  const { my_sharing, members, settings } = data.data
  const located = members.filter((m) => m.location)

  const enable = async () => {
    setError(null)
    if (!isSecureLocationContext()) return setError(STATUS_TEXT.insecure)
    if (!('geolocation' in navigator)) return setError(STATUS_TEXT.unsupported)
    setStarting(true)
    try {
      const pos = await currentPosition()
      await setSharing.mutateAsync(true)
      await uploadFix(familyId, { latitude: pos.coords.latitude, longitude: pos.coords.longitude, accuracy: pos.coords.accuracy, capturedAt: pos.timestamp })
      await qc.invalidateQueries({ queryKey: locationKeys.family(familyId) })
    } catch (e) {
      const geo = e as GeolocationPositionError
      if (typeof geo?.code === 'number') {
        setError(geo.code === 1 ? STATUS_TEXT.denied : STATUS_TEXT.unavailable)
      } else setError(errorMessage(e))
    } finally {
      setStarting(false)
    }
  }

  const disable = () => {
    setError(null)
    setSharing.mutate(false, { onError: (e) => setError(errorMessage(e)) })
  }

  return (
    <>
      <AppHeader backTo={`/families/${familyId}`} title="家庭位置" subtitle={family.data?.name} />
      <Page>
        <section className="mb-4 rounded-2xl border border-black/5 bg-white p-4 shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <p className="flex items-center gap-2 font-medium">
                {my_sharing ? <Radio className="h-4 w-4 text-emerald-600" aria-hidden /> : <MapPinOff className="h-4 w-4 text-slate-400" aria-hidden />}
                {my_sharing ? '我正在與這個家庭分享位置' : '我沒有分享位置'}
              </p>
              <p className="mt-1 text-xs text-slate-500" role="status" data-testid="sharing-status">
                {my_sharing ? STATUS_TEXT[status] || STATUS_TEXT.active : '預設不分享。開啟後只有這個家庭的成員看得到你最後回報的位置。'}
              </p>
            </div>
            {my_sharing ? (
              <Button variant="outline" onClick={disable} disabled={setSharing.isPending}>
                <MapPinOff className="h-4 w-4" /> 停止分享
              </Button>
            ) : (
              <Button onClick={() => void enable()} disabled={starting || setSharing.isPending}>
                <LocateFixed className="h-4 w-4" /> {starting ? '取得位置中…' : '開始分享我的位置'}
              </Button>
            )}
          </div>
          <FormError message={error} />
          <p className="mt-3 text-xs text-slate-500">
            網頁版只能在此 App 開啟且在前景時回報位置；手機鎖定、切換 App 或關閉瀏覽器後就會停止。地圖顯示的是「最後回報位置」，不是即時位置。
          </p>
        </section>

        {located.length > 0 ? (
          <LocationMap members={members} settings={settings} />
        ) : (
          <p className="rounded-2xl border border-dashed border-slate-300 bg-white/50 py-8 text-center text-sm text-slate-500">
            目前沒有成員分享位置
          </p>
        )}

        <h2 className="mb-2 mt-6 text-sm font-medium text-slate-500">成員</h2>
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3" data-testid="location-members">
          {members.map((m) => (
            <MemberRow key={m.user_id} m={m} />
          ))}
        </ul>
      </Page>
    </>
  )
}

function MemberRow({ m }: { m: LocationMember }) {
  const loc = m.location
  const badge = !m.sharing
    ? { text: '未分享', cls: 'bg-slate-100 text-slate-600' }
    : !loc
      ? { text: '分享中・尚無位置', cls: 'bg-sky-100 text-sky-800' }
      : loc.stale
        ? { text: '位置可能已過期', cls: 'bg-amber-100 text-amber-900' }
        : { text: '分享中', cls: 'bg-emerald-100 text-emerald-800' }
  return (
    <li className="rounded-2xl border border-black/5 bg-white p-3 shadow-card" data-testid="location-member">
      <div className="flex items-center gap-2">
        <Avatar id={m.user_id} name={m.display_name} />
        <span className="min-w-0 flex-1 truncate font-medium">
          {m.display_name}
          {m.is_me && <span className="ml-1 text-xs font-normal text-slate-500">（我）</span>}
        </span>
        <span className={cn('shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium', badge.cls)}>
          {loc?.stale && <AlertTriangle className="mr-0.5 inline h-3 w-3" aria-hidden />}
          {badge.text}
        </span>
      </div>
      {loc && (
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-xs text-slate-600">
          <dt className="flex items-center gap-1"><MapPin className="h-3 w-3" aria-hidden />最後位置</dt>
          <dd className="tabular-nums">{loc.latitude.toFixed(5)}, {loc.longitude.toFixed(5)}</dd>
          <dt>精確度</dt>
          <dd className="tabular-nums">約 {Math.round(loc.accuracy)} 公尺</dd>
          <dt className="flex items-center gap-1"><Clock className="h-3 w-3" aria-hidden />定位時間</dt>
          <dd className="tabular-nums">{formatTime(loc.captured_at)}</dd>
          <dt>更新時間</dt>
          <dd className="tabular-nums">{formatTime(loc.received_at)}</dd>
        </dl>
      )}
    </li>
  )
}
