/**
 * Browser location reporter (HTML5 Geolocation). Framework-free so it can be unit tested with a
 * fake `navigator.geolocation` and fake timers.
 *
 * - watchPosition is the primary source; a timer asks for a fresh fix every update interval
 *   (some browsers stop delivering watch updates while the device is still)
 * - a fix is uploaded when it moved >= threshold metres, or the interval passed since the last upload
 * - the capture time is the device's fix timestamp: a cached/duplicate fix (timestamp not newer than
 *   the last one seen) is never treated as a new position
 * - one upload at a time; failures back off exponentially (5 s .. 5 min)
 * - returning to the foreground asks for a fresh fix immediately
 * - stop() clears the watch, the timer and the visibility listener
 * Background tracking is NOT possible from a web page: locked phones and background tabs stop or
 * throttle updates. The UI therefore always shows "last reported", never "live".
 */

export type ReporterStatus = 'idle' | 'locating' | 'active' | 'denied' | 'unavailable' | 'error' | 'unsupported' | 'insecure'

export interface Fix {
  latitude: number
  longitude: number
  accuracy: number
  capturedAt: number // ms epoch, from the device fix
}

export type UploadResult = 'ok' | 'stale' | 'retry' | 'stopped'

export interface ReporterOptions {
  intervalMs: number
  thresholdMeters: number
  upload: (fix: Fix) => Promise<UploadResult>
  onStatus?: (s: ReporterStatus) => void
  now?: () => number
  doc?: Pick<Document, 'addEventListener' | 'removeEventListener' | 'visibilityState'>
}

const EARTH_RADIUS_M = 6_371_000

export function distanceMeters(a: { latitude: number; longitude: number }, b: { latitude: number; longitude: number }): number {
  const rad = Math.PI / 180
  const dLat = (b.latitude - a.latitude) * rad
  const dLon = (b.longitude - a.longitude) * rad
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a.latitude * rad) * Math.cos(b.latitude * rad) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)))
}

export class LocationReporter {
  private watchId: number | null = null
  private timer: ReturnType<typeof setInterval> | null = null
  private lastSeen = 0
  private lastUploaded: Fix | null = null
  private lastUploadAt = 0
  private inflight = false
  private failures = 0
  private retryAfter = 0
  private running = false
  private readonly now: () => number
  private readonly onVisible = () => {
    if (this.opts.doc?.visibilityState === 'visible') this.requestFix()
  }

  constructor(
    private readonly geo: Geolocation | undefined,
    private readonly opts: ReporterOptions,
  ) {
    this.now = opts.now ?? Date.now
  }

  start(): void {
    if (this.running) return
    if (!this.geo) return this.opts.onStatus?.('unsupported')
    this.running = true
    this.opts.onStatus?.('locating')
    this.watchId = this.geo.watchPosition(this.onPosition, this.onError, {
      enableHighAccuracy: true,
      maximumAge: 0,
      timeout: 30_000,
    })
    this.timer = setInterval(() => this.requestFix(), this.opts.intervalMs)
    this.opts.doc?.addEventListener('visibilitychange', this.onVisible)
  }

  stop(): void {
    this.running = false
    if (this.watchId !== null) this.geo?.clearWatch(this.watchId)
    this.watchId = null
    if (this.timer) clearInterval(this.timer)
    this.timer = null
    this.opts.doc?.removeEventListener('visibilitychange', this.onVisible)
  }

  isRunning() {
    return this.running
  }

  requestFix(): void {
    if (!this.running || !this.geo) return
    this.geo.getCurrentPosition(this.onPosition, this.onError, { enableHighAccuracy: true, maximumAge: 0, timeout: 30_000 })
  }

  private readonly onPosition = (p: GeolocationPosition): void => {
    if (!this.running) return
    const fix: Fix = {
      latitude: p.coords.latitude,
      longitude: p.coords.longitude,
      accuracy: p.coords.accuracy,
      capturedAt: p.timestamp,
    }
    if (fix.capturedAt <= this.lastSeen) return // cached or duplicate fix: not a new position
    this.lastSeen = fix.capturedAt
    this.opts.onStatus?.('active')
    const now = this.now()
    const due =
      !this.lastUploaded ||
      distanceMeters(this.lastUploaded, fix) >= this.opts.thresholdMeters ||
      now - this.lastUploadAt >= this.opts.intervalMs
    if (!due || this.inflight || now < this.retryAfter) return
    void this.send(fix)
  }

  private async send(fix: Fix): Promise<void> {
    this.inflight = true
    try {
      const r = await this.opts.upload(fix)
      if (r === 'stopped') return this.stop()
      if (r === 'retry') throw new Error('retry')
      this.failures = 0
      this.retryAfter = 0
      if (r === 'ok') {
        this.lastUploaded = fix
        this.lastUploadAt = this.now()
      }
    } catch {
      this.failures += 1
      this.retryAfter = this.now() + Math.min(5_000 * 2 ** (this.failures - 1), 300_000)
      this.opts.onStatus?.('error')
    } finally {
      this.inflight = false
    }
  }

  private readonly onError = (e: GeolocationPositionError): void => {
    if (!this.running) return
    if (e.code === 1) {
      // PERMISSION_DENIED: nothing will ever arrive; stop and tell the user
      this.opts.onStatus?.('denied')
      this.stop()
    } else {
      this.opts.onStatus?.(e.code === 2 ? 'unavailable' : 'error')
    }
  }
}
