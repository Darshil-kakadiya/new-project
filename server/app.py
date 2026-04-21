"""
NetShield LAN Dashboard - Flask + SocketIO Server
Fully real-time: all panels update every 1 second via WebSocket.
"""
import os, sys, threading, time, logging, socket
import logging

# Suppress Werkzeug logs for common SSL mismatch (400) to keep console clean
class SSLFilter(logging.Filter):
    def filter(self, record):
        return "code 400, message Bad request version" not in record.getMessage()

logging.getLogger('werkzeug').addFilter(SSLFilter())

# ── path fix so sub-modules can import each other ────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from flask import (Flask, render_template, request, jsonify,
                   redirect, url_for, session, flash)
from werkzeug.utils import secure_filename
from flask_socketio import SocketIO, emit

from server.network_monitor import get_bandwidth, get_devices, get_system_stats
from server.ai_engine       import ai_engine
from server.file_transfer   import (
    start_file_server,
    schedule_transfers,
    get_transfers,
    get_transfer_summary,
    log_web_transfer,
    get_local_ip,
)
from server.network_health   import get_network_health

_last_health = {}

def get_last_health():
    return _last_health

# ── App setup ─────────────────────────────────────────────────────────────────
app     = Flask(__name__,
                template_folder=os.path.join(ROOT, "templates"),
                static_folder  =os.path.join(ROOT, "static"))
app.secret_key = "netshield-secret-2026"

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")
APP_PORT = int(os.getenv("APP_PORT", "5050"))

# Cache-busting: providing a dynamic version to templates
@app.context_processor
def inject_version():
    return {'v': str(int(time.time()))}

# Simple admin creds (extend to DB as needed)
ADMIN_USER = "admin"
ADMIN_PASS = "netshield"

# ── Auth routes ───────────────────────────────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form.get("username")
        p = request.form.get("password")
        if u == ADMIN_USER and p == ADMIN_PASS:
            session["logged_in"] = True
            return redirect(url_for("dashboard"))
        flash("Invalid credentials")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

# ── Dashboard ─────────────────────────────────────────────────────────────────
@app.route("/")
def dashboard():
    if not session.get("logged_in"):
        return redirect(url_for("login"))
    return render_template("index.html")

# ── REST endpoints ─────────────────────────────────────────────────────────────
@app.route("/api/chat", methods=["POST"])
def chat():
    query = request.json.get("query", "")
    reply = ai_engine.respond(query)
    return jsonify({"reply": reply})

@app.route("/api/upload", methods=["POST"])
def upload_file():
    if "file" not in request.files:
        return jsonify({"ok": False, "msg": "No file part"}), 400
    file = request.files["file"]
    if file.filename == "":
        return jsonify({"ok": False, "msg": "No selected file"}), 400
    
    from werkzeug.utils import secure_filename
    filename = secure_filename(file.filename)
    upload_path = os.path.join(ROOT, "shared_files", filename)
    file.save(upload_path)
    
    # Log to transfer registry
    log_web_transfer(filename, os.path.getsize(upload_path), request.remote_addr, status="✅ Staged via Web")
    
    # NEW: Broadcast to all connected clients
    import hashlib
    file_id = hashlib.sha256(filename.encode()).hexdigest()[:8]
    
    # Use real LAN IP for mobile compatibility
    lan_ip = get_local_ip()
    download_url = f"http://{lan_ip}:{APP_PORT}/api/serve/{file_id}"
    
    socketio.emit("staged_asset", {
        "filename": filename,
        "url": download_url,
        "size": os.path.getsize(upload_path),
        "source": request.remote_addr
    })
    
    return jsonify({"ok": True, "path": upload_path, "filename": filename, "file_id": file_id})

@app.route("/api/sendfile", methods=["POST"])
def api_sendfile():
    target_ip = request.json.get("target_ip", "")
    file_path = request.json.get("file_path", "")
    mode = request.json.get("mode", "parallel")
    parallelism = request.json.get("parallelism", 4)
    chunk_size_kb = request.json.get("chunk_size_kb", 256)
    compression = request.json.get("compression", True)
    encryption = request.json.get("encryption", True)
    max_retries = request.json.get("max_retries", 3)
    ok, msg   = schedule_transfers(
        target_ip,
        file_path,
        mode=mode,
        parallelism=parallelism,
        chunk_size_kb=chunk_size_kb,
        compression=compression,
        encryption=encryption,
        max_retries=max_retries,
    )
    return jsonify({"ok": ok, "msg": msg})

@app.route("/api/serve/<file_id>")
def serve_file(file_id):
    """Bridge for mobile downloads. Matches file_id to hashed filename."""
    shared_path = os.path.join(ROOT, "shared_files")
    if not os.path.exists(shared_path):
        return "Not found", 404
    
    import hashlib
    for filename in os.listdir(shared_path):
        # We match based on the same 8-char hash of the SECURE FILENAME
        h = hashlib.sha256(filename.encode()).hexdigest()[:8]
        if h == file_id:
            from flask import send_from_directory
            # Log the serving event as an outgoing web transfer
            log_web_transfer(filename, os.path.getsize(os.path.join(shared_path, filename)), 
                             request.remote_addr, direction="↑ OUT", status="✅ Downloaded via Bridge", mode="Web Bridge")
            return send_from_directory(shared_path, filename, as_attachment=True)
    
    return "File not found or expired", 404

@app.route("/api/open-downloads", methods=["POST"])
def open_downloads():
    """Opens the local downloads directory on the PC."""
    from server.file_transfer import BASE_DIR
    try:
        import platform, subprocess
        if platform.system() == "Windows":
            os.startfile(BASE_DIR)
        elif platform.system() == "Darwin":
            subprocess.run(["open", BASE_DIR])
        else:
            subprocess.run(["xdg-open", BASE_DIR])
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "msg": str(e)}), 500

# ── Real-time push: broadcast every 1 second ──────────────────────────────────
def _broadcast_loop():
    while True:
        try:
            bw      = get_bandwidth()
            devices = get_devices()
            sys_s   = get_system_stats()
            ai_engine.feed(bw["upload"], bw["download"], len(devices), devices)
            transfers = get_transfers()
            network_health = get_network_health(
                bw["upload"],
                bw["download"],
                len(devices),
                sys_s["cpu"],
                sys_s["ram"],
                transfers,
                anomalies=ai_engine.anomaly_count
            )

            global _last_health
            _last_health = network_health

            from server.network_monitor import _auto_subnet
            from server.antigravity_sim import get_antigravity_state
            
            # Detect primary LAN IP for link generation
            lan_ip = get_local_ip()

            payload = {
                "upload":   round(bw["upload"],   2),
                "download": round(bw["download"], 2),
                "device_count": len(devices),
                "security": ai_engine.security_level(),
                "alerts":   ai_engine.get_alerts()[:5],
                "devices":  devices,
                "cpu":      sys_s["cpu"],
                "ram":      sys_s["ram"],
                "transfers": transfers,
                "transfer_summary": get_transfer_summary(),
                "network_health": network_health,
                "gateway": ai_engine.respond("/gateway").split(": ")[-1],
                "antigravity": get_antigravity_state(),
                "lan_ip": lan_ip,
                "port": APP_PORT,
            }
            socketio.emit("update", payload)
        except Exception as e:
            logging.error(f"Broadcast Loop Error: {e}")
        time.sleep(1)

# ── Start background threads ──────────────────────────────────────────────────
threading.Thread(target=_broadcast_loop,  daemon=True).start()
threading.Thread(target=start_file_server, daemon=True).start()

# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if sys.stdout.encoding.lower() != 'utf-8':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except:
            pass
    width = 42
    lan_ip = get_local_ip()
    print("\n  ╔" + "═" * (width) + "╗")
    print(f"  ║ {'NetShield LAN v2.0':^{width-2}} ║")
    print(f"  ║ {'Dashboard → http://localhost:' + str(APP_PORT):^{width-2}} ║")
    print(f"  ║ {'Mobile → http://' + lan_ip + ':' + str(APP_PORT):^{width-2}} ║")
    print(f"  ║ {'Login: admin / netshield':^{width-2}} ║")
    print("  ╚" + "═" * (width) + "╝\n")
    socketio.run(app, host="0.0.0.0", port=APP_PORT, debug=False, allow_unsafe_werkzeug=True)
