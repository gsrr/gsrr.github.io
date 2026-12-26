#!/usr/bin/env python3
"""mpg123 playback daemon.

Owns all playback state (single play / Play All sequencing), downloads (yt-dlp)
and the mpg123 process. app.py talks to it over a Unix socket. Every command
returns immediately; downloads and waiting for mpg123 run in background threads.

State model (see snapshot()):
    mode:    idle | single | play_all
    status:  stopped | downloading | playing | error
    current: {vid, title, url, path} | None
  - single play that ends normally -> mode=idle, status=stopped, current=None
  - single play that fails         -> mode=idle, status=error, current kept, error set
  - Play All finished / STOP       -> mode=idle, status=stopped, current=None

generation is bumped for every new playback intent (play, play_all, next, stop,
Play All advance). Async work (download workers, mpg123 watchers) captures the
generation it was started for and does nothing if it is no longer current.

Playlists: downloads.json is the song library ("全部歌曲", virtual, never stored
as a playlist); playlists.json holds user playlists {id: {name, songs: [vid]}}.
Playing a playlist copies its vids into state["queue"] (a snapshot), so editing,
renaming or deleting the saved playlist never changes the running queue.
queue_source / queue_id / queue_name describe where the queue came from; they are
display metadata only, sequencing still uses mode/queue/index.

Audio output: settings.json {"audio_device": ...} (written only by player.py) wins
over MPG123D_AUDIO_DEVICE, which wins over the built-in default. A new device is
used from the next mpg123 start; apply="now" restarts the current track on it.
"""
import os
import re
import sys
import json
import time
import socket
import signal
import secrets
import shutil
import tempfile
import threading
import traceback
import subprocess
import wave
from array import array
import math
from urllib.parse import urlparse, parse_qs

# Paths can be overridden by env vars (used for isolated testing)
SOCKET_PATH = os.environ.get("MPG123D_SOCKET", "/tmp/mpg123d.sock")
DOWNLOAD_DIR = os.environ.get("MPG123D_DOWNLOAD_DIR", "downloads")
MAP_FILE = os.environ.get("MPG123D_MAP_FILE", "downloads.json")
PLAYLIST_FILE = os.environ.get("MPG123D_PLAYLIST_FILE", "playlists.json")
OUTPUT_FILE = os.environ.get("MPG123D_OUTPUT", "/tmp/output")
SETTINGS_FILE = os.environ.get("MPG123D_SETTINGS_FILE", "settings.json")
ENV_AUDIO_DEVICE = os.environ.get("MPG123D_AUDIO_DEVICE")
BUILTIN_AUDIO_DEVICE = "plughw:0,3"
AUDIO_DEVICE_RE = re.compile(r"^[A-Za-z0-9_:,.=-]{1,64}$")

YTDLP = "/root/myproject/venv/bin/yt-dlp"
METADATA_TIMEOUT = 120    # seconds
DOWNLOAD_TIMEOUT = 1800   # seconds
STOP_TIMEOUT = 3          # seconds to wait after terminate() before kill()

VID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
PLAYLIST_ID_RE = re.compile(r"^pl_[0-9a-f]{12}$")
PLAYLIST_NAME_MAX = 100
LIBRARY_NAME = "全部歌曲"

os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


# -------------------------
# Shared state
#
# Lock order (never acquire in reverse):
#   proc_lock -> state_lock -> map_lock -> playlist_lock
#   state_lock:    playback state + mpg_proc/mpg_out; short critical sections only
#   proc_lock:     serializes stop-old/start-new of mpg123 (never two owned procs)
#   map_lock:      downloads.json read-modify-write
#   playlist_lock: playlists.json read-modify-write (only file I/O under it)
#   settings_lock: settings.json writes (never held together with other locks)
#   dl_lock:       active_downloads
# -------------------------
state_lock = threading.RLock()
proc_lock = threading.RLock()
map_lock = threading.Lock()
playlist_lock = threading.Lock()
settings_lock = threading.Lock()
dl_lock = threading.Lock()

state = {
    "mode": "idle",
    "status": "stopped",
    "queue": [],        # Play All: ordered list of vids
    "index": 0,
    "current": None,
    "generation": 0,
    "error": None,
    "queue_source": None,   # library | playlist | single | None (idle)
    "queue_id": None,       # playlist id when queue_source == playlist
    "queue_name": None,     # display name captured when the queue started
    "audio_device": ENV_AUDIO_DEVICE or BUILTIN_AUDIO_DEVICE,
    "audio_source": "env" if ENV_AUDIO_DEVICE else "builtin",   # settings | env | builtin
}
audio_test = {"device": None, "status": "idle", "error": None}   # idle | running | ok | failed
mpg_proc = None   # owned mpg123 Popen (the real mpg123 process, no shell)
mpg_out = None    # its OUTPUT_FILE handle

active_downloads = {}   # vid -> Download


def snapshot():
    """JSON-safe copy of the playback state."""
    with state_lock:
        cur = state["current"]
        return {
            "mode": state["mode"],
            "status": state["status"],
            "current": dict(cur) if cur else None,
            "index": state["index"],
            "queue_length": len(state["queue"]),
            "generation": state["generation"],
            "error": state["error"],
            "queue_source": state["queue_source"],
            "queue_id": state["queue_id"],
            "queue_name": state["queue_name"],
            "audio_device": state["audio_device"],
            "pid": mpg_proc.pid if mpg_proc else None,
        }


def _is_current(gen, vid=None):
    with state_lock:
        if gen != state["generation"]:
            return False
        cur = state["current"]
        return vid is None or (cur is not None and cur["vid"] == vid)


def _set_idle_locked(status="stopped"):
    state["mode"] = "idle"
    state["status"] = status
    state["current"] = None
    state["queue"] = []
    state["index"] = 0
    state["queue_source"] = None
    state["queue_id"] = None
    state["queue_name"] = None


# -------------------------
def cleanup():
    if os.path.exists(SOCKET_PATH):
        os.remove(SOCKET_PATH)


# -------------------------
# downloads.json (player.py is the only writer)
# -------------------------
def load_map():
    if not os.path.exists(MAP_FILE):
        return {}
    with open(MAP_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def atomic_write_json(path, data):
    """Atomic write: temp file in the same directory, fsync, then os.replace().
    A failed write leaves the old file untouched."""
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(path) + ".", suffix=".tmp",
                               dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def save_map(data):
    atomic_write_json(MAP_FILE, data)


def update_map_entry(vid, entry):
    """Reload the latest map and change only this vid."""
    with map_lock:
        mapping = load_map()
        mapping[vid] = entry
        save_map(mapping)


# -------------------------
# playlists.json (player.py is the only writer)
# -------------------------
class PlaylistFileError(Exception):
    """playlists.json exists but cannot be parsed; it is never overwritten."""


def load_playlists():
    """{id: {"name": str, "songs": [vid, ...]}}; a missing file means no playlists."""
    if not os.path.exists(PLAYLIST_FILE):
        return {}
    try:
        with open(PLAYLIST_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        log(f"cannot read {PLAYLIST_FILE}: {e}")
        raise PlaylistFileError(f"{PLAYLIST_FILE} is unreadable or malformed; not modified")
    valid = isinstance(data, dict) and all(
        isinstance(v, dict) and isinstance(v.get("name"), str) and isinstance(v.get("songs"), list)
        for v in data.values())
    if not valid:
        log(f"unexpected structure in {PLAYLIST_FILE}")
        raise PlaylistFileError(f"{PLAYLIST_FILE} has an unexpected structure; not modified")
    return data


def save_playlists(data):
    atomic_write_json(PLAYLIST_FILE, data)


def new_playlist_id(existing):
    while True:
        pid = "pl_" + secrets.token_hex(6)
        if pid not in existing:
            return pid


def clean_playlist_name(name):
    """Returns (name, error). Names are display data only."""
    if not isinstance(name, str):
        return None, "missing playlist name"
    name = name.strip()
    if not name:
        return None, "playlist name must not be empty"
    if len(name) > PLAYLIST_NAME_MAX:
        return None, f"playlist name is longer than {PLAYLIST_NAME_MAX} characters"
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        return None, "playlist name must not contain control characters"
    return name, None


def playlist_id_arg(data):
    pid = data.get("id")
    if not isinstance(pid, str) or not PLAYLIST_ID_RE.match(pid):
        return None
    return pid


# -------------------------
# Audio output (settings.json is written only by player.py)
# -------------------------
def list_audio_devices():
    """ALSA playback devices from /proc/asound, plus "default"."""
    devices = [{"id": "default", "label": "系統預設 (default)"}]
    cards = {}
    try:
        with open("/proc/asound/cards", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"\s*(\d+)\s+\[[^\]]*\]:\s*(.*)", line)
                if m:
                    cards[int(m.group(1))] = m.group(2).split(" - ")[-1].strip()
    except OSError:
        pass
    try:
        with open("/proc/asound/pcm", encoding="utf-8", errors="replace") as f:
            for line in f:
                # "00-03: HDMI 0 : HDMI 0 : playback 1"
                m = re.match(r"(\d+)-(\d+):\s*([^:]*):", line)
                if not m or "playback" not in line:
                    continue
                c, d = int(m.group(1)), int(m.group(2))
                dev = f"plughw:{c},{d}"
                card = cards.get(c, f"card {c}")
                devices.append({"id": dev, "label": f"{card} · {m.group(3).strip()} ({dev})"})
    except OSError:
        pass
    return devices


def audio_devices_with_current():
    devices = list_audio_devices()
    with state_lock:
        cur = state["audio_device"]
    if all(d["id"] != cur for d in devices):
        devices.append({"id": cur, "label": f"{cur}（目前設定，系統未列出）"})
    return devices


def load_settings():
    """Apply settings.json at startup. A malformed file is logged and ignored
    (it only holds the audio device; the next save replaces it)."""
    if not os.path.exists(SETTINGS_FILE):
        return
    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        dev = data.get("audio_device") if isinstance(data, dict) else None
        if isinstance(dev, str) and AUDIO_DEVICE_RE.match(dev):
            with state_lock:
                state["audio_device"] = dev
                state["audio_source"] = "settings"
        else:
            log(f"ignoring {SETTINGS_FILE}: no valid audio_device")
    except (OSError, ValueError) as e:
        log(f"ignoring unreadable {SETTINGS_FILE}: {e}")


def _tone_wav(path, seconds=0.8, freq=880, rate=44100):
    n = int(seconds * rate)
    fade = int(0.02 * rate)
    samples = array("h")
    for i in range(n):
        env = min(1.0, i / fade, (n - 1 - i) / fade)
        v = int(0.3 * 32767 * env * math.sin(2 * math.pi * freq * i / rate))
        samples.extend((v, v))
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())


def _run_audio_test(dev):
    """Play a short tone with aplay on dev (worker thread). This only proves the
    device opens; whether anything is audible cannot be detected."""
    status, err, tmp = "failed", None, None
    try:
        aplay = shutil.which("aplay")
        if not aplay:
            err = "aplay not installed (alsa-utils)"
        else:
            fd, tmp = tempfile.mkstemp(prefix="mpg123d-test-", suffix=".wav")
            os.close(fd)
            _tone_wav(tmp)
            r = subprocess.run([aplay, "-q", "-D", dev, tmp], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=10)
            if r.returncode == 0:
                status = "ok"
            else:
                lines = [l for l in r.stderr.strip().splitlines() if l.strip()]
                err = (lines[-1] if lines else f"aplay exit code {r.returncode}")[:200]
    except subprocess.TimeoutExpired:
        err = "timeout"
    except OSError as e:
        err = str(e)
    finally:
        if tmp and os.path.exists(tmp):
            os.remove(tmp)
    with state_lock:
        audio_test.update(status=status, error=err)
    log(f"audio test: device={dev} status={status}" + (f" error={err}" if err else ""))


# -------------------------
# Songs / URLs
# -------------------------
def parse_vid(url):
    """Extract a YouTube video id; None if url is not a supported YouTube URL."""
    if not isinstance(url, str) or not url.strip():
        return None
    u = url.strip()
    if "://" not in u:
        u = "https://" + u
    try:
        p = urlparse(u)
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    parts = [x for x in p.path.split("/") if x]
    cand = None
    if host == "youtu.be":
        cand = parts[0] if parts else None
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        if p.path == "/watch":
            cand = parse_qs(p.query).get("v", [None])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            cand = parts[1]
    return cand if cand and VID_RE.match(cand) else None


def watch_url(vid):
    return f"https://www.youtube.com/watch?v={vid}"


def default_path(vid):
    return os.path.join(DOWNLOAD_DIR, f"{vid}.mp3")


def song_entry(vid, item=None, url=None):
    """Build a `current` entry from a downloads.json item (or minimal info)."""
    item = item or {}
    return {
        "vid": vid,
        "title": item.get("title"),
        "url": item.get("url") or url or watch_url(vid),
        "path": default_path(vid),
    }


# -------------------------
# Download (blocking; only ever called from worker threads)
# -------------------------
class Download:
    def __init__(self):
        self.done = threading.Event()
        self.ok = False
        self.reason = None


def fetch_metadata(url):
    cmd = [
        YTDLP,
        "-j",
        "--no-warnings",
        "--extractor-args", "youtube:player_js_version=actual",
        url
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=METADATA_TIMEOUT
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"metadata error: {e}")
        return None

    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        info = json.loads(proc.stdout)
    except ValueError:
        return None
    if not isinstance(info, dict):
        return None

    return {
        "vid": info.get("id"),
        "title": info.get("title"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader"),
        "thumbnail": info.get("thumbnail"),
    }


def download(vid, url):
    """Download vid unless present. Returns (ok, reason).
    Concurrent requests for the same vid share one yt-dlp run."""
    with dl_lock:
        dl = active_downloads.get(vid)
        owner = dl is None
        if owner:
            dl = active_downloads[vid] = Download()
    if not owner:
        log(f"download already running, waiting: vid={vid}")
        dl.done.wait()
        return dl.ok, dl.reason

    try:
        dl.ok, dl.reason = _download(vid, url)
    except Exception as e:
        dl.ok, dl.reason = False, f"unexpected error: {e!r}"
    finally:
        with dl_lock:
            active_downloads.pop(vid, None)
        dl.done.set()
    return dl.ok, dl.reason


def _download(vid, url):
    path = default_path(vid)
    if os.path.exists(path):
        return True, None

    src = watch_url(vid)
    meta = fetch_metadata(src)
    if meta is None:
        return False, "metadata fetch failed (video unavailable?)"

    cmd = [
        YTDLP, "-x", "--audio-format", "mp3",
        "--no-check-certificate",
        "--extractor-args", "youtube:player_js_version=actual",
        "-o", path, src
    ]
    try:
        with open(OUTPUT_FILE, "a") as out:
            ret = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL,
                                 timeout=DOWNLOAD_TIMEOUT).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"yt-dlp error: {e}"
    if ret != 0:
        return False, f"yt-dlp exit code {ret}"
    if not os.path.exists(path):
        return False, "yt-dlp finished but output file is missing"

    update_map_entry(vid, {
        "vid": vid,
        "title": meta.get("title"),
        "url": url,
        "path": path,
        "timestamp": int(time.time())
    })
    return True, None


# -------------------------
# mpg123 process ownership
# -------------------------
def _stop_owned_proc():
    """Terminate and reap the owned mpg123, if any. Never touches other mpg123s."""
    global mpg_proc, mpg_out
    with proc_lock:
        with state_lock:
            proc, out = mpg_proc, mpg_out
            mpg_proc = mpg_out = None
        if proc is None:
            return
        if proc.poll() is None:
            log(f"terminating mpg123: pid={proc.pid}")
            proc.terminate()
            try:
                proc.wait(timeout=STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                log(f"mpg123 did not exit, killing: pid={proc.pid}")
                proc.kill()
                proc.wait()
        if out:
            out.close()


def _start_playback(vid, gen):
    """Start mpg123 for the current track if gen is still current.
    Returns an error string if mpg123 could not be started, else None."""
    global mpg_proc, mpg_out
    with proc_lock:
        if not _is_current(gen, vid):
            log(f"stale start ignored: vid={vid} gen={gen}")
            return None
        _stop_owned_proc()
        with state_lock:
            # re-check: STOP/NEXT may have happened while the old proc was stopping
            if not _is_current(gen, vid):
                log(f"stale start ignored: vid={vid} gen={gen}")
                return None
            path = state["current"]["path"]
            out = None
            try:
                out = open(OUTPUT_FILE, "w")
                proc = subprocess.Popen(
                    ["mpg123", "-v", "-o", "alsa", "-a", state["audio_device"], path],
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL
                )
            except OSError as e:
                if out:
                    out.close()
                return f"mpg123 start failed: {e}"
            mpg_proc, mpg_out = proc, out
            state["status"] = "playing"
            log(f"starting mpg123: vid={vid} pid={proc.pid} gen={gen} device={state['audio_device']}")
    threading.Thread(target=_watch, args=(proc, out, vid, gen), daemon=True).start()
    return None


def _watch(proc, out, vid, gen):
    """Wait for one mpg123 process; act only if it is still the current one."""
    global mpg_proc, mpg_out
    rc = proc.wait()
    with state_lock:
        if gen != state["generation"] or mpg_proc is not proc:
            log(f"stale watcher ignored: vid={vid} rc={rc} "
                f"watcher_gen={gen} current_gen={state['generation']}")
            return
        mpg_proc = mpg_out = None
        out.close()
        if rc == 0:
            log(f"playback completed: vid={vid}")
            if state["mode"] == "play_all":
                next_gen = _advance_locked()
            else:
                _set_idle_locked()
                next_gen = None
        else:
            next_gen = _on_error_locked(vid, f"mpg123 exit code {rc}")
    if next_gen:
        _resolve(next_gen)


# -------------------------
# Sequencing
# -------------------------
def _advance_locked():
    """Move Play All to the next queue item (caller holds state_lock).
    Returns the new generation, or None if the queue is finished."""
    state["generation"] += 1
    try:
        with map_lock:
            mapping = load_map()
    except (OSError, ValueError) as e:
        log(f"cannot read {MAP_FILE}: {e}")
        mapping = {}
    while True:
        old = state["index"]
        state["index"] += 1
        if state["index"] >= len(state["queue"]):
            log("play_all finished")
            _set_idle_locked()
            return None
        vid = state["queue"][state["index"]]
        log(f"advancing: {old} -> {state['index']}")
        item = mapping.get(vid)
        if item is None:
            log(f"skipping deleted song: vid={vid}")
            continue
        state["current"] = song_entry(vid, item)
        state["status"] = "stopped"
        return state["generation"]


def _on_error_locked(vid, reason):
    """Current track failed (caller holds state_lock). Play All moves on,
    single play stops with status=error. Returns generation to resolve or None."""
    log(f"track failed: vid={vid} reason={reason}")
    state["error"] = f"{vid}: {reason}"
    if state["mode"] == "play_all":
        return _advance_locked()
    state["mode"] = "idle"
    state["status"] = "error"
    return None


def _track_failed(vid, gen, reason):
    with state_lock:
        if not _is_current(gen, vid):
            log(f"stale failure ignored: vid={vid} reason={reason}")
            return
        next_gen = _on_error_locked(vid, reason)
    if next_gen:
        _resolve(next_gen)


def _resolve(gen):
    """Play state['current'] for generation gen: start the local file now, or
    download it in a background worker first. Never blocks on the network."""
    with state_lock:
        if gen != state["generation"] or state["current"] is None:
            return
        cur = dict(state["current"])
        local = os.path.exists(cur["path"])
        log(f"resolving: index={state['index']} vid={cur['vid']} local={local}")
        if not local:
            state["status"] = "downloading"

    if local:
        err = _start_playback(cur["vid"], gen)
        if err:
            _track_failed(cur["vid"], gen, err)
        return

    try:
        open(OUTPUT_FILE, "w").close()
    except OSError:
        pass
    log(f"downloading: vid={cur['vid']}")
    threading.Thread(target=_download_worker, args=(cur, gen), daemon=True).start()


def _download_worker(cur, gen):
    vid = cur["vid"]
    ok, reason = download(vid, cur["url"])
    with state_lock:
        if not _is_current(gen, vid):
            log(f"stale download ignored: vid={vid} ok={ok} "
                f"worker_gen={gen} current_gen={state['generation']}")
            return
    if not ok:
        log(f"download failed: vid={vid} reason={reason}")
        _track_failed(vid, gen, reason)
        return
    log(f"download completed: vid={vid}")

    # a single play of a new URL has no title until metadata is saved
    try:
        with map_lock:
            title = load_map().get(vid, {}).get("title")
    except (OSError, ValueError):
        title = None
    with state_lock:
        if _is_current(gen, vid) and title:
            state["current"]["title"] = title

    err = _start_playback(vid, gen)
    if err:
        _track_failed(vid, gen, err)


# -------------------------
# Commands (must all return quickly)
# -------------------------
def cmd_play(data):
    url = data.get("url")
    vid = parse_vid(url)
    if not vid:
        return {"ok": False, "error": "invalid YouTube url", "code": 400}
    with map_lock:
        item = load_map().get(vid)
    with state_lock:
        state["generation"] += 1
        gen = state["generation"]
        state["mode"] = "single"
        state["status"] = "stopped"
        state["queue"] = []
        state["index"] = 0
        state["current"] = song_entry(vid, item, url)
        state["error"] = None
        state["queue_source"] = "single"
        state["queue_id"] = None
        state["queue_name"] = None
    log(f"play requested: vid={vid} gen={gen}")
    _stop_owned_proc()
    _resolve(gen)
    return {"ok": True, "url": url, "vid": vid, "state": snapshot()}


def _start_queue(queue, mapping, source, queue_id, queue_name, label):
    """Replace playback with a Play All queue snapshot and start its first item.
    Used by both the library ("全部歌曲") and user playlists."""
    with state_lock:
        state["generation"] += 1
        gen = state["generation"]
        state["mode"] = "play_all"
        state["status"] = "stopped"
        state["queue"] = list(queue)
        state["index"] = 0
        state["current"] = song_entry(queue[0], mapping.get(queue[0]))
        state["error"] = None
        state["queue_source"] = source
        state["queue_id"] = queue_id
        state["queue_name"] = queue_name
    log(f"{label} started: queue={len(queue)} gen={gen}")
    _stop_owned_proc()
    _resolve(gen)
    return {"ok": True, "state": snapshot()}


def cmd_play_all(data):
    with map_lock:
        mapping = load_map()
    # same order as /api/list: newest timestamp first
    items = sorted(mapping.values(), key=lambda x: x.get("timestamp", 0), reverse=True)
    queue = [x["vid"] for x in items if VID_RE.match(str(x.get("vid") or ""))]
    if not queue:
        return {"ok": False, "error": "no songs", "code": 409}
    return _start_queue(queue, mapping, "library", None, LIBRARY_NAME, "play_all")


def cmd_play_playlist(data):
    pid = playlist_id_arg(data)
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    with map_lock:
        mapping = load_map()
    with playlist_lock:
        playlists = load_playlists()
    pl = playlists.get(pid)
    if pl is None:
        return {"ok": False, "error": "playlist not found", "code": 404}
    if not pl["songs"]:
        return {"ok": False, "error": "playlist is empty", "code": 409}
    queue = []
    for vid in pl["songs"]:
        if isinstance(vid, str) and VID_RE.match(vid) and vid in mapping:
            queue.append(vid)
        else:
            log(f"playlist entry missing from library: {vid}")
    if not queue:
        return {"ok": False, "error": "playlist has no songs in the library", "code": 409}
    # everything validated before the current playback is replaced
    return _start_queue(queue, mapping, "playlist", pid, pl["name"], f"play_playlist id={pid}")


def cmd_next(data):
    # optional "index": the index the client saw; if the backend already moved
    # on (e.g. the track just ended naturally), this NEXT is stale and ignored
    expect = data.get("index")
    with state_lock:
        if state["mode"] != "play_all":
            return {"ok": False, "error": "not in play_all mode", "code": 409}
        if isinstance(expect, int) and expect != state["index"]:
            log(f"stale next ignored: expected index={expect} current={state['index']}")
            return {"ok": True, "ignored": True, "state": snapshot()}
        log(f"next requested: index={state['index']}")
        gen = _advance_locked()
    _stop_owned_proc()
    if gen:
        _resolve(gen)
    return {"ok": True, "state": snapshot()}


def cmd_stop(data):
    with state_lock:
        state["generation"] += 1
        _set_idle_locked()
        state["error"] = None
    log("stop requested")
    _stop_owned_proc()
    return {"ok": True}


def cmd_status(data):
    return {"ok": True, **snapshot()}


def cmd_delete(data):
    vid = data.get("vid")
    if not isinstance(vid, str) or not VID_RE.match(vid):
        return {"ok": False, "error": "missing or invalid vid", "code": 400}
    with map_lock:
        mapping = load_map()
        if vid not in mapping:
            return {"ok": False, "error": "vid not found", "code": 404}
        with playlist_lock:
            # read (and validate) playlists before changing anything
            playlists = load_playlists()
            touched = [pid for pid, pl in playlists.items() if vid in pl["songs"]]
            for pid in touched:
                playlists[pid]["songs"] = [v for v in playlists[pid]["songs"] if v != vid]
            del mapping[vid]
            save_map(mapping)
            if touched:
                save_playlists(playlists)
                log(f"removed from playlists: vid={vid} playlists={touched}")

    # 刪除對應的音檔（如果存在）
    filepath = default_path(vid)
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
            log(f"deleted file: {filepath}")
        except OSError as e:
            log(f"failed to delete file {filepath}: {e}")
    log(f"deleted vid: {vid}")
    return {"ok": True, "removed_from_playlists": touched}


# -------------------------
# Audio commands
# -------------------------
def cmd_audio(data):
    devices = audio_devices_with_current()
    with state_lock:
        return {"ok": True, "devices": devices, "current": state["audio_device"],
                "source": state["audio_source"], "test": dict(audio_test)}


def cmd_audio_set(data):
    dev = data.get("device")
    apply = data.get("apply", "next")
    if apply not in ("next", "now"):
        return {"ok": False, "error": "apply must be next or now", "code": 400}
    if not isinstance(dev, str) or dev not in {d["id"] for d in audio_devices_with_current()}:
        return {"ok": False, "error": "unknown audio device", "code": 400}
    with settings_lock:
        atomic_write_json(SETTINGS_FILE, {"audio_device": dev})
    restart, gen = False, None
    with state_lock:
        state["audio_device"] = dev
        state["audio_source"] = "settings"
        if apply == "now" and state["status"] == "playing" and state["current"] is not None:
            # same track, same queue position, new device (starts from the beginning)
            state["generation"] += 1
            gen = state["generation"]
            state["status"] = "stopped"
            restart = True
    log(f"audio device set: {dev} apply={apply} restart={restart}")
    if restart:
        _stop_owned_proc()
        _resolve(gen)
    return {"ok": True, "device": dev, "restarted": restart}


def cmd_audio_test(data):
    with state_lock:
        cur = state["audio_device"]
    dev = data.get("device") or cur
    if not isinstance(dev, str) or dev not in {d["id"] for d in audio_devices_with_current()}:
        return {"ok": False, "error": "unknown audio device", "code": 400}
    with state_lock:
        if audio_test["status"] == "running":
            return {"ok": False, "error": "a test is already running", "code": 409}
        audio_test.update(device=dev, status="running", error=None)
        snap = dict(audio_test)
    threading.Thread(target=_run_audio_test, args=(dev,), daemon=True).start()
    return {"ok": True, "test": snap}


# -------------------------
# Playlist commands
# -------------------------
def cmd_playlists(data):
    with playlist_lock:
        playlists = load_playlists()
    return {"ok": True, "playlists": [
        {"id": pid, "name": pl["name"], "song_count": len(pl["songs"])}
        for pid, pl in playlists.items()
    ]}


def cmd_playlist_get(data):
    pid = playlist_id_arg(data)
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    with map_lock:
        mapping = load_map()
    with playlist_lock:
        playlists = load_playlists()
    pl = playlists.get(pid)
    if pl is None:
        return {"ok": False, "error": "playlist not found", "code": 404}
    songs, missing = [], []
    for vid in pl["songs"]:
        item = mapping.get(vid) if isinstance(vid, str) else None
        if item is None:
            missing.append(vid)
            continue
        songs.append({"vid": vid, "title": item.get("title"),
                      "url": item.get("url"), "path": item.get("path")})
    return {"ok": True, "id": pid, "name": pl["name"], "songs": songs, "missing": missing}


def cmd_playlist_create(data):
    name, err = clean_playlist_name(data.get("name"))
    if err:
        return {"ok": False, "error": err, "code": 400}
    with playlist_lock:
        playlists = load_playlists()
        pid = new_playlist_id(playlists)
        playlists[pid] = {"name": name, "songs": []}
        save_playlists(playlists)
    log(f"playlist created: id={pid}")
    return {"ok": True, "id": pid, "name": name, "song_count": 0}


def cmd_playlist_rename(data):
    pid = playlist_id_arg(data)
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    name, err = clean_playlist_name(data.get("name"))
    if err:
        return {"ok": False, "error": err, "code": 400}
    with playlist_lock:
        playlists = load_playlists()
        if pid not in playlists:
            return {"ok": False, "error": "playlist not found", "code": 404}
        playlists[pid]["name"] = name
        save_playlists(playlists)
    # a running queue keeps the name it started with (snapshot)
    log(f"playlist renamed: id={pid}")
    return {"ok": True, "id": pid, "name": name}


def cmd_playlist_delete(data):
    pid = playlist_id_arg(data)
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    with playlist_lock:
        playlists = load_playlists()
        if pid not in playlists:
            return {"ok": False, "error": "playlist not found", "code": 404}
        del playlists[pid]
        save_playlists(playlists)
    # songs, files and a running queue from this playlist are not touched
    log(f"playlist deleted: id={pid}")
    return {"ok": True}


def cmd_playlist_add(data):
    pid = playlist_id_arg(data)
    vid = data.get("vid")
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    if not isinstance(vid, str) or not VID_RE.match(vid):
        return {"ok": False, "error": "missing or invalid vid", "code": 400}
    with map_lock:
        if vid not in load_map():
            return {"ok": False, "error": "song not in library", "code": 404}
        # map_lock stays held so a concurrent library delete cannot leave an orphan
        with playlist_lock:
            playlists = load_playlists()
            pl = playlists.get(pid)
            if pl is None:
                return {"ok": False, "error": "playlist not found", "code": 404}
            if vid in pl["songs"]:
                return {"ok": True, "added": False, "already_exists": True}
            pl["songs"].append(vid)
            save_playlists(playlists)
    log(f"playlist add: id={pid} vid={vid}")
    return {"ok": True, "added": True, "already_exists": False}


def cmd_playlist_remove(data):
    pid = playlist_id_arg(data)
    vid = data.get("vid")
    if not pid:
        return {"ok": False, "error": "missing or invalid playlist id", "code": 400}
    if not isinstance(vid, str):
        return {"ok": False, "error": "missing vid", "code": 400}
    with playlist_lock:
        playlists = load_playlists()
        pl = playlists.get(pid)
        if pl is None:
            return {"ok": False, "error": "playlist not found", "code": 404}
        if vid not in pl["songs"]:
            return {"ok": True, "removed": False}
        pl["songs"] = [v for v in pl["songs"] if v != vid]
        save_playlists(playlists)
    # the library, the mp3 and a running queue snapshot are not touched
    log(f"playlist remove: id={pid} vid={vid}")
    return {"ok": True, "removed": True}


COMMANDS = {
    "play": cmd_play,
    "play_all": cmd_play_all,
    "next": cmd_next,
    "stop": cmd_stop,
    "status": cmd_status,
    "delete": cmd_delete,
    "playlists": cmd_playlists,
    "playlist_get": cmd_playlist_get,
    "playlist_create": cmd_playlist_create,
    "playlist_rename": cmd_playlist_rename,
    "playlist_delete": cmd_playlist_delete,
    "playlist_add": cmd_playlist_add,
    "playlist_remove": cmd_playlist_remove,
    "play_playlist": cmd_play_playlist,
    "audio": cmd_audio,
    "audio_set": cmd_audio_set,
    "audio_test": cmd_audio_test,
}


def handle(msg):
    try:
        data = json.loads(msg)
    except ValueError:
        return {"ok": False, "error": "bad json", "code": 400}
    if not isinstance(data, dict):
        return {"ok": False, "error": "bad json", "code": 400}

    fn = COMMANDS.get(data.get("cmd"))
    if fn is None:
        return {"ok": False, "error": "unknown command", "code": 400}
    try:
        return fn(data)
    except PlaylistFileError as e:
        return {"ok": False, "error": str(e), "code": 500}
    except Exception as e:
        log(f"command failed: cmd={data.get('cmd')} error={e!r}")
        traceback.print_exc()
        return {"ok": False, "error": f"internal error: {e}", "code": 500}


# -------------------------
def shutdown(*_):
    with state_lock:
        state["generation"] += 1
        _set_idle_locked()
    _stop_owned_proc()
    cleanup()
    log("mpg123 daemon stopped")
    sys.exit(0)


def main():
    cleanup()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(SOCKET_PATH)
    sock.listen(8)

    load_settings()
    log("🎵 mpg123 daemon started")
    log(f"audio device: {state['audio_device']} ({state['audio_source']})")

    while True:
        conn, _ = sock.accept()
        try:
            conn.settimeout(5)
            msg = conn.recv(65536).decode("utf-8", errors="replace")
            resp = handle(msg)
            conn.sendall(json.dumps(resp, ensure_ascii=False).encode())
        except Exception as e:
            log(f"connection error: {e!r}")
        finally:
            conn.close()


# -------------------------
if __name__ == "__main__":
    signal.signal(signal.SIGTERM, shutdown)
    main()
