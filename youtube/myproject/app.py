import os
import json
import socket
from flask import Flask, request, jsonify, render_template

app = Flask(__name__)

# =========================
# 設定
# =========================
# Paths can be overridden by env vars (used for isolated testing)
SOCKET_PATH = os.environ.get("MPG123D_SOCKET", "/tmp/mpg123d.sock")
OUTPUT_FILE = os.environ.get("MPG123D_OUTPUT", "/tmp/output")
MAP_FILE = os.environ.get("MPG123D_MAP_FILE", "downloads.json")
PORT = int(os.environ.get("PORT", "8888"))

DAEMON_TIMEOUT = 5  # seconds; player.py answers every command immediately


# downloads.json is written only by player.py; app.py just reads it
def load_map():
    if not os.path.exists(MAP_FILE):
        return {}
    with open(MAP_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


# =========================
# IPC helper
# =========================
def send_daemon(payload: dict):
    """Send one command to player.py. Returns (response dict, HTTP status)."""
    if not os.path.exists(SOCKET_PATH):
        return {"ok": False, "error": "daemon not running"}, 503

    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(DAEMON_TIMEOUT)
        try:
            s.connect(SOCKET_PATH)
            s.sendall(json.dumps(payload).encode())
            chunks = []
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            s.close()
        resp = json.loads(b"".join(chunks).decode())
    except socket.timeout:
        return {"ok": False, "error": "daemon timeout"}, 504
    except (OSError, ValueError) as e:
        return {"ok": False, "error": f"daemon unavailable: {e}"}, 503

    status = resp.pop("code", None) or (200 if resp.get("ok") else 400)
    return resp, status


def daemon_response(payload: dict):
    resp, status = send_daemon(payload)
    return jsonify(resp), status

# =========================
# 頁面
# =========================
@app.route("/")
def index():
    return render_template("index.html")

# =========================
# API: 播放（單首，會取消全部播放）
# =========================
@app.route("/api/play", methods=["POST"])
def api_play():
    data = request.get_json(silent=True) or {}

    url = data.get("yurl")
    print("play:", url)

    if not url:
        return jsonify({"ok": False, "error": "missing url"}), 400

    return daemon_response({
        "cmd": "play",
        "url": url,
    })

# =========================
# API: 全部播放 / 下一首
# =========================
@app.route("/api/play_all", methods=["POST"])
def api_play_all():
    return daemon_response({"cmd": "play_all"})


@app.route("/api/next", methods=["POST"])
def api_next():
    data = request.get_json(silent=True) or {}
    payload = {"cmd": "next"}
    if isinstance(data.get("index"), int):
        payload["index"] = data["index"]
    return daemon_response(payload)


# =========================
# API: 停止
# =========================
@app.route("/api/stop", methods=["POST"])
def api_stop():
    return daemon_response({
        "cmd": "stop"
    })

# =========================
# API: 播放狀態
# =========================
@app.route("/api/status")
def api_status():
    return daemon_response({"cmd": "status"})

# =========================
# API: 讀取 mpg123 / yt-dlp output（只供顯示用）
# =========================
@app.route("/api/read_output")
def api_read_output():
    if not os.path.exists(OUTPUT_FILE):
        return jsonify({
            "content": "",
            "size": 0
        })

    try:
        with open(OUTPUT_FILE, "r", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        return jsonify({
            "content": "",
            "size": 0,
            "error": str(e)
        })

    return jsonify({
        "content": content,
        "size": len(content)
    })

@app.route("/api/list", methods=["GET"])
def api_list():
    mapping = load_map()

    result = sorted(
        mapping.values(),
        key=lambda x: x.get("timestamp", 0),
        reverse=True
    )

    sanitized = []
    for item in result:
        sanitized.append({
            "vid": item.get("vid"),
            "title": item.get("title"),
            "url": item.get("url"),
        })

    return jsonify(sanitized)

# =========================
# API: 刪除（由 player.py 修改 downloads.json 與音檔）
# =========================
@app.route("/api/delete", methods=["POST"])
def api_delete():
    data = request.get_json(silent=True) or {}
    vid = data.get("vid")
    if not vid:
        return jsonify({"ok": False, "error": "missing vid"}), 400

    return daemon_response({"cmd": "delete", "vid": vid})


# =========================
# API: 播放清單（playlists.json 由 player.py 讀寫；「全部歌曲」不是播放清單）
# =========================
@app.route("/api/playlists", methods=["GET"])
def api_playlists():
    resp, status = send_daemon({"cmd": "playlists"})
    if not resp.get("ok"):
        return jsonify(resp), status
    return jsonify(resp["playlists"])


@app.route("/api/playlists", methods=["POST"])
def api_playlist_create():
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "playlist_create", "name": data.get("name")})


@app.route("/api/playlists/<pid>", methods=["GET"])
def api_playlist_get(pid):
    return daemon_response({"cmd": "playlist_get", "id": pid})


@app.route("/api/playlists/<pid>/rename", methods=["POST"])
def api_playlist_rename(pid):
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "playlist_rename", "id": pid, "name": data.get("name")})


@app.route("/api/playlists/<pid>/delete", methods=["POST"])
def api_playlist_delete(pid):
    return daemon_response({"cmd": "playlist_delete", "id": pid})


@app.route("/api/playlists/<pid>/songs", methods=["POST"])
def api_playlist_add(pid):
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "playlist_add", "id": pid, "vid": data.get("vid")})


@app.route("/api/playlists/<pid>/songs/remove", methods=["POST"])
def api_playlist_remove(pid):
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "playlist_remove", "id": pid, "vid": data.get("vid")})


@app.route("/api/playlists/<pid>/play", methods=["POST"])
def api_playlist_play(pid):
    return daemon_response({"cmd": "play_playlist", "id": pid})


# =========================
# API: 音效輸出（settings.json 由 player.py 讀寫）
# =========================
@app.route("/api/audio", methods=["GET"])
def api_audio():
    return daemon_response({"cmd": "audio"})


@app.route("/api/audio", methods=["POST"])
def api_audio_set():
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "audio_set", "device": data.get("device"), "apply": data.get("apply", "next")})


@app.route("/api/audio/test", methods=["POST"])
def api_audio_test():
    data = request.get_json(silent=True) or {}
    return daemon_response({"cmd": "audio_test", "device": data.get("device")})


# =========================
# 啟動
# =========================
if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False
    )
