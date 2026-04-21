import base64
import hashlib
import json
import math
import os
import queue
import socket
import struct
import threading
import time
import zlib
import platform
import subprocess
import logging

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from concurrent.futures import ThreadPoolExecutor

def get_local_ip():
    """Detects the primary LAN IPv4 address, avoiding localhost."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

def discover_devices(subnet=None):
    """
    Scans the local subnet for NetShield nodes by attempting TCP connections to CONTROL_PORT.
    Returns a list of discovered device dictionaries.
    """
    if subnet is None:
        local_ip = get_local_ip()
        if local_ip == "127.0.0.1": return []
        prefix = local_ip.rsplit(".", 1)[0]
        subnet_ips = [f"{prefix}.{i}" for i in range(1, 255)]
    else:
        # User defined subnet logic could go here
        subnet_ips = []

    discovered = []
    # Always include 'Self' in the list for UI feedback
    local_ip = get_local_ip()
    discovered.append({
        "ip": local_ip,
        "name": f"{socket.gethostname()} (You)",
        "type": "PC",
        "status": "🟢 Local"
    })

    def probe(ip):
        if ip == local_ip: return
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.0) # Increased for reliability on slower Wi-Fi
            if sock.connect_ex((ip, CONTROL_PORT)) == 0:
                _send_message(sock, {"action": "discovery_ping"})
                res = _recv_message(sock)
                if res.get("action") == "discovery_pong":
                    discovered.append({
                        "ip": ip,
                        "name": res.get("name", "Unknown Node"),
                        "type": res.get("type", "Device"),
                        "status": "🟢 Online"
                    })
            sock.close()
        except: pass

    with ThreadPoolExecutor(max_workers=50) as executor:
        executor.map(probe, subnet_ips)
    return discovered

def get_save_directory():
    """Detects the OS and returns the most appropriate Downloads directory."""
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "Downloads"),
        "/sdcard/Download",
        os.path.join(home, "download"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    fallback = os.path.join(home, "NetShield_Files")
    os.makedirs(fallback, exist_ok=True)
    return fallback

BASE_DIR = get_save_directory()
META_DIR = os.path.join(BASE_DIR, ".netshield_meta")
os.makedirs(BASE_DIR, exist_ok=True)
os.makedirs(META_DIR, exist_ok=True)

CONTROL_PORT = 9092
DATA_PORT = 9093
SOCKET_TIMEOUT = 12
DEFAULT_PARALLELISM = 8
DEFAULT_MAX_RETRIES = 3
SOCKET_BUFFER_SIZE = 2 * 1024 * 1024

MASTER_SECRET = os.getenv("TRANSFER_SECRET", "netshield-lan-secret").encode("utf-8")
MASTER_KEY = hashlib.sha256(MASTER_SECRET).digest()

_transfer_log = []
_log_lock = threading.Lock()
_sessions = {}
_session_lock = threading.Lock()
_server_started = False
_server_start_lock = threading.Lock()

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger("FileTransfer")

def _get_unique_filename(base_dir, filename):
    name, ext = os.path.splitext(filename)
    counter = 1
    final_path = os.path.join(base_dir, filename)
    while os.path.exists(final_path):
        final_path = os.path.join(base_dir, f"{name} ({counter}){ext}")
        counter += 1
    return final_path

def _cleanup_stale_sessions():
    while True:
        time.sleep(60)
        now = time.time()
        to_delete = []
        with _session_lock:
            for sid, sess in _sessions.items():
                if now - sess.get("last_activity", 0) > 600:
                    to_delete.append(sid)
            for sid in to_delete:
                _sessions.pop(sid, None)

def _tune_socket(sock):
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SOCKET_BUFFER_SIZE)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SOCKET_BUFFER_SIZE)
    except: pass
    return sock

def _recv_exact(sock, size):
    buf = bytearray()
    while len(buf) < size:
        try:
            chunk = sock.recv(size - len(buf))
            if not chunk: raise ConnectionError("Socket closed prematurely")
            buf.extend(chunk)
        except (socket.timeout, ConnectionError) as e:
            raise ConnectionError(f"Receive failed: {e}")
    return bytes(buf)

def _send_message(sock, payload):
    data = json.dumps(payload).encode("utf-8")
    sock.sendall(struct.pack("!I", len(data)) + data)

def _recv_message(sock):
    raw_len = _recv_exact(sock, 4)
    data_len = struct.unpack("!I", raw_len)[0]
    return json.loads(_recv_exact(sock, data_len).decode("utf-8"))

def _safe_name(filename):
    return os.path.basename(filename).replace("..", "_")

def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk: break
            digest.update(chunk)
    return digest.hexdigest()

def _session_key(transfer_id):
    return hashlib.sha256(MASTER_KEY + transfer_id.encode("utf-8")).digest()

def _now(): return time.time()

def _meta_path(transfer_id): return os.path.join(META_DIR, f"{transfer_id}.json")
def _part_path(transfer_id): return os.path.join(META_DIR, f"{transfer_id}.part")
def _load_received_chunks(meta): return set(meta.get("received_chunks", []))

def _ensure_entry(direction, transfer_id, filename, size, addr, mode, parallelism, compression, encryption):
    with _log_lock:
        for entry in _transfer_log:
            if entry["id"] == transfer_id and entry["direction"] == direction and entry["addr"] == addr and not entry["completed_at"]:
                return entry
        entry = {
            "id": transfer_id, "filename": filename, "size": size, "direction": direction,
            "status": "Negotiating", "progress": 0, "addr": addr, "mode": mode,
            "parallelism": parallelism, "compression": compression, "encryption": encryption,
            "throughput_mbps": 0.0, "avg_rtt_ms": 0.0, "retries": 0, "chunk_loss_pct": 0.0,
            "compression_ratio": 1.0, "network_bytes": 0, "logical_bytes": 0,
            "started_at": _now(), "completed_at": None, "duration_sec": 0.0,
        }
        _transfer_log.append(entry)
        return entry

def _update_entry(entry, **changes):
    with _log_lock: entry.update(changes)

def _save_meta(session):
    payload = {
        "transfer_id": session["id"], "filename": session["filename"], "file_sha256": session["file_sha256"],
        "filesize": session["filesize"], "total_chunks": session["total_chunks"],
        "received_chunks": sorted(list(session["received_chunks"])), "updated_at": _now()
    }
    try:
        with open(session["meta_path"], "w") as f: json.dump(payload, f)
    except: pass

def _mark_complete(entry, success, status):
    duration = max(0.001, _now() - entry["started_at"])
    throughput = (entry["logical_bytes"] / 1024 / 1024) / duration
    _update_entry(entry, status=status, progress=100 if success else entry["progress"],
                 completed_at=_now(), duration_sec=round(duration, 2), throughput_mbps=round(throughput, 2))

def _get_session(transfer_id):
    with _session_lock: return _sessions.get(transfer_id)

def _put_session(transfer_id, session):
    with _session_lock:
        session["last_activity"] = _now()
        _sessions[transfer_id] = session

def _build_receive_session(meta, addr):
    tid = meta["transfer_id"]
    session = _get_session(tid)
    if session: return session

    meta_file = _meta_path(tid)
    loaded = {}
    if os.path.exists(meta_file):
        try:
            with open(meta_file, "r") as f: loaded = json.load(f)
        except: pass

    # Check if final file already exists and matches hash
    final_path = os.path.join(BASE_DIR, _safe_name(meta["filename"]))
    if os.path.exists(final_path):
        try:
            if _hash_file(final_path) == meta["file_sha256"]:
                loaded["received_chunks"] = list(range(meta["total_chunks"]))
        except: pass
    else:
        final_path = _get_unique_filename(BASE_DIR, _safe_name(meta["filename"]))

    session = {
        "id": tid, "filename": meta["filename"], "file_sha256": meta["file_sha256"],
        "filesize": meta["filesize"], "total_chunks": meta["total_chunks"],
        "received_chunks": _load_received_chunks(loaded), "part_path": _part_path(tid),
        "meta_path": meta_file, "final_path": final_path,
        "last_activity": _now(), "file_lock": threading.Lock(),
        "entry": _ensure_entry("↓ IN", tid, meta["filename"], meta["filesize"], addr,
                               meta["mode"], meta["parallelism"], meta["compression"], meta["encryption"])
    }
    
    if not os.path.exists(session["part_path"]):
        with open(session["part_path"], "wb") as f: f.truncate(meta["filesize"])
    
    _save_meta(session)
    _put_session(tid, session)
    
    progress = int(len(session["received_chunks"]) / max(1, session["total_chunks"]) * 100)
    _update_entry(session["entry"], status="Resuming" if progress > 0 else "Negotiating", progress=progress)
    return session

def _handle_control(conn, addr):
    try:
        conn.settimeout(SOCKET_TIMEOUT)
        while True:
            try:
                message = _recv_message(conn)
            except (ConnectionError, EOFError, json.JSONDecodeError):
                break # Client disconnected or done
                
            action = message.get("action")
            
            if action == "discovery_ping":
                _send_message(conn, {
                    "action": "discovery_pong",
                    "name": socket.gethostname(),
                    "type": "PC" if platform.system() == "Windows" else "Mobile"
                })
                continue # Wait for more potential requests

            if action == "init":
                transfer_id = message["file_sha256"][:16]
                session = _build_receive_session({
                    "transfer_id": transfer_id, "filename": message["filename"], "file_sha256": message["file_sha256"],
                    "filesize": message["filesize"], "total_chunks": message["total_chunks"], "mode": message["mode"],
                    "parallelism": message["parallelism"], "compression": message["compression"], "encryption": message["encryption"]
                }, addr[0])
                
                missing = sorted(set(range(session["total_chunks"])) - session["received_chunks"])
                _send_message(conn, {"ok": True, "transfer_id": transfer_id, "missing_chunks": missing, "completed": not missing})
            elif action == "finalize":
                session = _get_session(message["transfer_id"])
                if not session: 
                    _send_message(conn, {"ok": False, "error": "Unknown transfer"})
                    continue
                
                if _hash_file(session["part_path"]) != session["file_sha256"]:
                    _update_entry(session["entry"], status="❌ Verification Failed")
                    _send_message(conn, {"ok": False, "error": "Integrity failed"})
                    continue
                
                os.replace(session["part_path"], session["final_path"])
                if os.path.exists(session["meta_path"]): os.remove(session["meta_path"])
                _mark_complete(session["entry"], True, "✅ Complete")
                logger.info(f"Transfer COMPLETED: {session['filename']} -> {session['final_path']}")
                _send_message(conn, {"ok": True, "path": session["final_path"]})
    except Exception as e:
        logger.error(f"Control channel error: {e}")
    finally:
        conn.close()

def _handle_chunk_connection(conn, addr):
    try:
        conn.settimeout(SOCKET_TIMEOUT)
        while True:
            try:
                header = _recv_message(conn)
            except (ConnectionError, EOFError, json.JSONDecodeError):
                break # Worker finished sending and closed connection
                
            payload = _recv_exact(conn, header["payload_size"])
            session = _get_session(header["transfer_id"])
            if not session: continue
            
            plaintext = payload
            if header["encrypted"]:
                nonce = base64.b64decode(header["nonce"])
                aesgcm = AESGCM(_session_key(header["transfer_id"]))
                plaintext = aesgcm.decrypt(nonce, payload, None)
            if header["compressed"]: plaintext = zlib.decompress(plaintext)
            
            if hashlib.sha256(plaintext).hexdigest() != header["checksum"]: raise ValueError("CRC failed")
            
            with session["file_lock"]:
                with open(session["part_path"], "r+b") as f:
                    f.seek(header["offset"])
                    f.write(plaintext)
                session["received_chunks"].add(header["chunk_index"])
                session["last_activity"] = _now()
                _save_meta(session)
            
            progress = int(len(session["received_chunks"]) / max(1, session["total_chunks"]) * 100)
            _update_entry(session["entry"], status="Receiving", progress=progress, 
                         network_bytes=session["entry"]["network_bytes"] + len(payload),
                         logical_bytes=session["entry"]["logical_bytes"] + len(plaintext))
            _send_message(conn, {"ok": True})
    except Exception as e:
        logger.debug(f"Chunk connection error: {e}")
    finally:
        conn.close()

def _serve_control():
    srv = _tune_socket(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", CONTROL_PORT))
    srv.listen(50)
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=_handle_control, args=(_tune_socket(conn), addr), daemon=True).start()

def _serve_data():
    srv = _tune_socket(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", DATA_PORT))
    srv.listen(100)
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=_handle_chunk_connection, args=(_tune_socket(conn), addr), daemon=True).start()

def start_file_server():
    global _server_started
    with _server_start_lock:
        if _server_started: return
        threading.Thread(target=_serve_control, daemon=True).start()
        threading.Thread(target=_serve_data, daemon=True).start()
        threading.Thread(target=_cleanup_stale_sessions, daemon=True).start()
        _server_started = True

def _chunk_plaintext(filepath, chunk_size, chunk_index):
    offset = chunk_index * chunk_size
    with open(filepath, "rb") as handle:
        handle.seek(offset)
        return offset, handle.read(chunk_size)

def _send_chunk(sock, transfer_id, chunk_index, offset, data, comp, enc):
    checksum = hashlib.sha256(data).hexdigest()
    payload, compressed = data, False
    if comp:
        cp = zlib.compress(data, level=6)
        if len(cp) < len(data): payload, compressed = cp, True
    nonce, encrypted = "", False
    if enc:
        aesgcm = AESGCM(_session_key(transfer_id))
        nb = os.urandom(12)
        payload = aesgcm.encrypt(nb, payload, None)
        nonce, encrypted = base64.b64encode(nb).decode("utf-8"), True

    started = time.time()
    _send_message(sock, {"transfer_id": transfer_id, "chunk_index": chunk_index, "offset": offset,
                       "original_size": len(data), "payload_size": len(payload), "checksum": checksum,
                       "compressed": compressed, "encrypted": encrypted, "nonce": nonce})
    sock.sendall(payload)
    ack = _recv_message(sock)
    rtt = (time.time() - started) * 1000
    return ack, len(payload), rtt

def send_file(target_ip, filepath, mode="parallel", parallelism=DEFAULT_PARALLELISM, chunk_size_kb=1024, compression=True, encryption=True, max_retries=DEFAULT_MAX_RETRIES):
    # Determine parameters
    chunk_size = int(chunk_size_kb or 1024) * 1024
    if not os.path.exists(filepath): return False, "File not found"
    filesize = os.path.getsize(filepath)
    file_sha256 = _hash_file(filepath)
    transfer_id = file_sha256[:16]
    
    # ── LOGGING START (Ensures UI visibility even if target is offline) ────────
    # Use real LAN IP instead of localhost for logs
    if target_ip in ["127.0.0.1", "localhost"]:
        target_ip = get_local_ip()

    entry = _ensure_entry("↑ OUT", transfer_id, os.path.basename(filepath), filesize, target_ip, mode, parallelism, compression, encryption)
    _update_entry(entry, status="Probing Target...")
    
    try:
        # Validate connection before sending
        test = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        test.settimeout(1.5) # Fast 1.5s reachability check
        test.connect((target_ip, CONTROL_PORT))
        test.close()
    except Exception as e:
        _update_entry(entry, status=f"❌ Unreachable: {target_ip}", progress=0)
        return False, f"Target {target_ip} Refused"
    
    total_chunks = math.ceil(filesize / chunk_size)
    
    try:
        _update_entry(entry, status="Negotiating Session")
        sock = _tune_socket(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        sock.settimeout(SOCKET_TIMEOUT); sock.connect((target_ip, CONTROL_PORT))
        _send_message(sock, {"action": "init", "filename": entry["filename"], "filesize": filesize, "file_sha256": file_sha256,
                           "chunk_size": chunk_size, "total_chunks": total_chunks, "mode": mode,
                           "parallelism": parallelism, "compression": compression, "encryption": encryption})
        res = _recv_message(sock); sock.close()
        if not res.get("ok"): 
            _update_entry(entry, status=f"❌ {res.get('error')}")
            return False, res.get("error")
    except Exception as e: 
        _update_entry(entry, status=f"❌ {str(e)}")
        return False, str(e)

    if res.get("completed"):
        _mark_complete(entry, True, "✅ Complete (Sync)")
        return True, "Done"

    missing = queue.Queue()
    for c in res["missing_chunks"]: missing.put(c)
    state = {"acked": 0, "logical": 0, "network": 0, "err": None, "lock": threading.Lock()}

    def worker():
        worker_sock = None
        while state["err"] is None:
            try: ci = missing.get_nowait()
            except queue.Empty: break
            off, data = _chunk_plaintext(filepath, chunk_size, ci)
            
            success = False
            for attempt in range(max_retries + 1):
                try:
                    if not worker_sock:
                        worker_sock = _tune_socket(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
                        worker_sock.settimeout(SOCKET_TIMEOUT)
                        worker_sock.connect((target_ip, DATA_PORT))
                    
                    ack, psize, rtt = _send_chunk(worker_sock, transfer_id, ci, off, data, compression, encryption)
                    with state["lock"]:
                        state["acked"] += 1; state["logical"] += len(data); state["network"] += psize
                        _update_entry(entry, status="Sending", progress=int(state["acked"]/(len(res["missing_chunks"]) or 1)*100),
                                     network_bytes=state["network"], logical_bytes=state["logical"], avg_rtt_ms=rtt)
                    success = True
                    break
                except (socket.timeout, ConnectionError, OSError) as e:
                    if worker_sock:
                        try: worker_sock.close()
                        except: pass
                        worker_sock = None
                    with _log_lock:
                        entry["retries"] += 1
                    
                    # Provide specific feedback for firewall/network issues
                    err_str = str(e)
                    if "10061" in err_str: state["err"] = "Connection refused (Check Firewall)"
                    elif "10060" in err_str: state["err"] = "Connection timed out (Check Network)"
                    else: state["err"] = f"Socket Error: {err_str}"
                    
                    if attempt < max_retries:
                        time.sleep(1.0) # wait before retry
                        state["err"] = None # clear error for retry
                    else:
                        break # max retries reached

        if worker_sock:
            try: worker_sock.close()
            except: pass

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(parallelism)]
    for t in threads: t.start()
    for t in threads: t.join()
    
    if state["err"]: 
        _update_entry(entry, status=f"❌ {state['err']}")
        return False, state["err"]
    
    try:
        _update_entry(entry, status="Verifying Hash")
        sock = _tune_socket(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        sock.settimeout(SOCKET_TIMEOUT); sock.connect((target_ip, CONTROL_PORT))
        _send_message(sock, {"action": "finalize", "transfer_id": transfer_id})
        fres = _recv_message(sock); sock.close()
        if fres.get("ok"): _mark_complete(entry, True, "✅ Complete")
        else: _update_entry(entry, status=f"❌ {fres.get('error')}")
        return fres.get("ok"), fres.get("error")
    except Exception as e: 
        _update_entry(entry, status=f"❌ {str(e)}")
        return False, str(e)

def schedule_transfers(target_ips, filepath, **kwargs):
    """
    Improved broadcast system.
    Parses comma-separated IPs, tracks them individually, and launches simultaneous TCP threads.
    """
    targets = [t.strip() for t in target_ips.replace("\n", ",").replace(" ", ",").split(",") if t.strip()]
    if not targets: return False, "No valid targets"
    
    report = {"started": [], "failed": []}
    unique_targets = set()
    for ip in targets:
        if ip in ["localhost", "127.0.0.1"]: ip = get_local_ip()
        unique_targets.add(ip)

    for ip in unique_targets:
        try:
            # Launch per-device thread for simultaneous broadcast
            threading.Thread(target=send_file, args=(ip, filepath), kwargs=kwargs, daemon=True).start()
            report["started"].append(ip)
        except Exception as e:
            report["failed"].append(f"{ip}: {str(e)}")

    status_msg = f"Broadcast: {len(report['started'])} started, {len(report['failed'])} failed."
    return True, status_msg

def log_web_transfer(filename, size_bytes, addr, direction="↓ IN", status="✅ Staged via Web", progress=100, mode="Web Bridge"):
    """Logs a successful web-based transfer as a unified event."""
    with _log_lock:
        tid = hashlib.md5(f"web-{filename}-{time.time()}".encode()).hexdigest()[:8]
        entry = {
            "id": tid,
            "filename": filename,
            "size": size_bytes,
            "addr": addr,
            "direction": direction,
            "progress": progress,
            "status": status,
            "mode": mode,
            "type": "Web Relay",
            "throughput_mbps": 0.0,
            "avg_rtt_ms": 0.0,
            "retries": 0,
            "chunk_loss_pct": 0.0,
            "compression_ratio": 1.0,
            "network_bytes": size_bytes,
            "logical_bytes": size_bytes,
            "started_at": time.time(),
            "completed_at": time.time(),
            "duration_sec": 0.0,
        }
        _transfer_log.append(entry)
        if len(_transfer_log) > 50:
            _transfer_log.pop(0)
    return tid

def get_transfers():
    with _log_lock: return [dict(e) for e in reversed(_transfer_log[-20:])]

def get_transfer_summary():
    with _log_lock:
        outs = [e for e in _transfer_log if e["direction"] == "↑ OUT" and e["completed_at"]]
    
    def _stats(mode):
        subset = [e for e in outs if e["mode"] == mode]
        if not subset: return {"count": 0, "avg_throughput_mbps": 0.0, "avg_duration_sec": 0.0}
        return {
            "count": len(subset),
            "avg_throughput_mbps": round(sum(e["throughput_mbps"] for e in subset) / len(subset), 2),
            "avg_duration_sec": round(sum(e["duration_sec"] for e in subset) / len(subset), 2)
        }

    return {
        "normal": _stats("normal"),
        "parallel": _stats("parallel"),
        "total_files": len(outs)
    }

def get_network_health(*args):
    # Bridge back to network_health.py as called in app.py
    from server.network_health import get_network_health as gnh
    return gnh(*args)
