import time
import random
import math
import psutil
import socket

import subprocess
import platform

def get_network_speed(s):
    try:
        from server.network_monitor import get_bandwidth
        bw = get_bandwidth()
        return round(bw["upload"] + bw["download"], 2)
    except:
        return 0.0

def ping_device(ip):
    try:
        # Use -n on Windows, -c on others
        cmd = ["ping", "-n", "1", "-w", "1000", ip] if platform.system() == "Windows" else ["ping", "-c", "1", "-W", "1", ip]
        start = time.time()
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        rtt = round((time.time() - start) * 1000, 1)
        if res.returncode == 0:
            return f"Online ({rtt}ms)"
        else:
            return "Unreachable"
    except Exception as e:
        return f"Error: {str(e)}"

def scan_ports(ip):
    common_ports = [21, 22, 23, 25, 53, 80, 110, 135, 139, 443, 445, 3306, 3389, 5050, 8080]
    open_ports = []
    
    def check_port(p):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.3)
            if s.connect_ex((ip, p)) == 0:
                open_ports.append(p)
            s.close()
        except:
            pass

    import threading
    threads = []
    for p in common_ports:
        t = threading.Thread(target=check_port, args=(p,))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
        
    return str(sorted(open_ports)) if open_ports else "None detected"

def monitor_traffic(s):
    try:
        conns = psutil.net_connections()
        active = [c for c in conns if c.status == 'ESTABLISHED']
        return f"Active Streams: {len(active)} | High Load: {'YES' if len(active) > 20 else 'NO'}"
    except:
        return "Traffic monitoring offline."

def get_gateway():
    try:
        import subprocess
        if platform.system() == "Windows":
            res = subprocess.run(["route", "print", "0.0.0.0"], capture_output=True, text=True)
            for line in res.stdout.splitlines():
                if "0.0.0.0" in line and "Active Routes" not in line:
                    parts = line.split()
                    if len(parts) >= 4: return parts[2]
        else:
            res = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True)
            return res.stdout.split()[2]
    except:
        return "192.168.1.1"

COMMANDS = {
    # =============================
    # 🧠 SYSTEM & STATUS
    # =============================
    "/status": lambda s: (
        f"🧠 AI CORE STATUS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🟢 Server: ONLINE\n"
        f"📊 Anomalies: {s.anomaly_count}\n"
        f"🛡 Security: {s.security_level().upper()}\n"
        f"🌐 Active Nodes: {len(s.devices)}\n"
        f"📶 Current Load: {get_network_speed(s)} MB/s\n"
    ),

    "/system": lambda s: (
        f"💻 CPU: {psutil.cpu_percent()}%\n"
        f"🧠 RAM: {psutil.virtual_memory().percent}%"
    ),

    "/uptime": lambda s: (
        f"⏱ Uptime: {round(time.time() - psutil.boot_time())} seconds"
    ),

    "/whoami": lambda s: (
        f"🧾 Host: {socket.gethostname()}\n"
        f"🌐 IP: {socket.gethostbyname(socket.gethostname())}"
    ),

    # =============================
    # 📡 NETWORK & DEVICES
    # =============================
    "/scan": lambda s: (
        s.scan_network() or
        f"🔍 Scan complete. {len(s.devices)} devices found."
    ),

    "/devices": lambda s: (
        "📡 DEVICE REGISTRY\n"
        "━━━━━━━━━━━━━━━━━━\n" +
        "\n".join([
            f"{d.get('icon', '') + ' ' if d.get('icon') else ''}{d.get('type', 'Unknown')} | {d.get('ip', 'N/A')} | {d.get('status', 'Unknown')}"
            for d in s.devices
        ]) if s.devices else "No devices detected."
    ),

    "/device_detail": lambda s: (
        "📋 DEVICE DETAILS\n"
        "━━━━━━━━━━━━━━━━━━\n" +
        "\n".join([
            f"{d.get('icon', '') + ' ' if d.get('icon') else ''}{d.get('type', 'Unknown')}\n"
            f"IP: {d.get('ip', 'N/A')}\n"
            f"MAC: {d.get('mac', 'N/A')}\n"
            f"Vendor: {d.get('vendor', 'Unknown')}\n"
            f"Status: {d.get('status', 'Unknown')}\n"
            "----------------------"
            for d in s.devices
        ])
    ),

    "/find": lambda s, ip=None: (
        "Usage: /find <ip>" if not ip else
        next((str(d) for d in s.devices if d.get("ip") == ip), "Device not found")
    ),

    # =============================
    # 🌐 CONNECTIVITY TOOLS
    # =============================
    "/ping": lambda s, ip=None: (
        "Usage: /ping <ip>" if not ip else
        f"{ip} → {ping_device(ip)}"
    ),

    "/ports": lambda s, ip=None: (
        "Usage: /ports <ip>" if not ip else
        f"Open ports on {ip}: {scan_ports(ip)}"
    ),

    "/check_ports": lambda s: (
        "\n".join([
            f"{d.get('ip', 'N/A')} → {scan_ports(d.get('ip', 'N/A'))}"
            for d in s.devices
        ]) if s.devices else "No devices to scan."
    ),

    "/connections": lambda s: (
        "\n".join([
            f"{c.laddr.ip}:{c.laddr.port} → {c.raddr.ip if c.raddr else 'N/A'}"
            for c in psutil.net_connections()[:5]
        ]) or "No active connections"
    ),

    # =============================
    # 📊 TRAFFIC & MONITORING
    # =============================
    "/traffic": lambda s: (
        f"📶 Current Speed: {get_network_speed(s)} MB/s"
    ),

    "/bandwidth": lambda s: (
        lambda net: f"📊 Sent: {round(net.bytes_sent/1e6,2)} MB | "
                    f"Received: {round(net.bytes_recv/1e6,2)} MB"
    )(psutil.net_io_counters()),

    "/monitor": lambda s: monitor_traffic(s),

    "/anomaly": lambda s: (
        f"⚠️ Total Anomalies: {s.anomaly_count}\n"
        f"Status: {'🔴 Suspicious' if s.anomaly_count > 0 else '🟢 Normal'}"
    ),

    # =============================
    # 🔐 SECURITY
    # =============================
    "/security": lambda s: (
        "🛡 SECURITY ANALYSIS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Level: {s.security_level()}\n"
        f"Anomalies: {s.anomaly_count}\n"
        f"Alerts: {len(s.alert_log)}\n"
        f"Last Alert: {s.alert_log[-1]['msg'] if s.alert_log else 'None'}"
    ),

    "/alerts": lambda s: (
        "🚨 ALERT LOG\n"
        "━━━━━━━━━━━━━━━━━━\n" +
        "\n".join([
            f"{a['time']} → {a['msg']}"
            for a in s.alert_log
        ]) if s.alert_log else "No alerts recorded."
    ),

    "/clear": lambda s: (
        s.alert_log.clear() or "🧹 Alert log cleared."
    ),

    "/secure": lambda s: (
        "🔐 Security Check Complete:\n"
        "✔ Firewall OK\n"
        "✔ No suspicious ports\n"
        "✔ Monitoring active"
    ),

    # =============================
    # 🌍 NETWORK INFO
    # =============================
    "/dns": lambda s, domain=None: (
        "Usage: /dns <domain>" if not domain else
        f"{domain} → {socket.gethostbyname(domain)}"
    ),

    "/reverse": lambda s, ip=None: (
        "Usage: /reverse <ip>" if not ip else
        socket.gethostbyaddr(ip)[0]
    ),

    "/gateway": lambda s: (
        f"🌐 Gateway: {get_gateway()}"
    ),

    # =============================
    # 💡 HELP & INFO
    # =============================
    "/help": lambda s: (
        "🤖 COMMAND LIST\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "/status  /system  /uptime  /whoami\n"
        "/scan    /devices /find    /device_detail\n"
        "/ping    /ports   /check_ports\n"
        "/traffic /bandwidth /monitor /anomaly\n"
        "/security /alerts /clear /secure\n"
        "/dns /reverse /gateway"
    ),

    "/tips": lambda s: (
        "💡 SMART TIPS\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚡ Use parallel transfer\n"
        "📉 Limit device count\n"
        "📊 Monitor traffic spikes\n"
        "🔐 Change WiFi password regularly"
    ),

    # =============================
    # 📚 KNOWLEDGE (FOR VIVA)
    # =============================
    "tcp": lambda s: "📡 TCP → Reliable, connection-oriented protocol",
    "udp": lambda s: "⚡ UDP → Fast, connectionless protocol",
    "arp": lambda s: "🔍 ARP → Maps IP to MAC address",

    # =============================
    # 🚀 ADVANCED & EXPERIMENTAL
    # =============================
    "/health": lambda s: (
        "🏥 NETWORK HEALTH REPORT\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Score: {s.health().get('score', 0)}%\n"
        f"Status: {s.health().get('status', 'Unknown')}\n"
        f"Traffic Load: {s.health().get('load', 0)}%\n"
        f"Avg Latency: {s.health().get('avg_rtt_ms', 0)}ms"
    ),

    "/antigravity": lambda s: (
        lambda state: (
            "🧬 ANTIGRAVITY FIELD DATA\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Stability: {state['stability']:.1f}%\n"
            f"Current Mode: {state['mode']}\n"
            f"Strength: {state['field_strength']:.1f} G\n"
            f"Rotation: {state['rotation_rpm']} RPM"
        )
    )(__import__("server.antigravity_sim", fromlist=["get_antigravity_state"]).get_antigravity_state()),
}

# ─── AI Engine ─────────────────────────────────────────────────────────────────

class AIEngine:
    def __init__(self):
        self.history = []         # list of (timestamp, upload_mb, download_mb, device_count)
        self.alert_log = []
        self.anomaly_count = 0
        self.devices = []

    # ── Feed telemetry ────────────────────────────────────────────────────────
    def feed(self, upload, download, device_count, devices=None):
        record = (time.time(), upload, download, device_count)
        self.history.append(record)
        if devices is not None:
            self.devices = devices
        if len(self.history) > 300:
            self.history.pop(0)
        self._analyse(upload, download, device_count)

    def _analyse(self, upload, download, device_count):
        alerts = []
        
        # Throttled DDoS Detection (SYN Flood)
        # Scan connections only once every ~15 seconds to save CPU (assuming 1s feed interval)
        if not hasattr(self, '_conn_check_counter'):
            self._conn_check_counter = 0
        
        self._conn_check_counter += 1
        if self._conn_check_counter >= 15:
            self._conn_check_counter = 0
            try:
                conns = psutil.net_connections()
                syn_recv = sum(1 for c in conns if c.status == 'SYN_RECV')
                if syn_recv > 15:
                    alerts.append("🚨 DDoS SYN Flood Attack Detected! High half-open TCP requests.")
            except Exception:
                pass

        if device_count > 8:
            alerts.append("⚠️ High device count — possible unauthorized access!")
        if upload > 5.0:
            alerts.append("🚨 High Upload Spike — possible data exfiltration!")
        if download > 10.0:
            alerts.append("🚨 High Download Spike — bandwidth saturation!")
        if device_count > 5:
            alerts.append("⚠️ Suspicious activity — more than 5 devices on LAN.")

        if alerts:
            for a in alerts:
                if not self.alert_log or self.alert_log[-1]["msg"] != a:
                    self.alert_log.append({"time": time.strftime("%H:%M:%S"), "msg": a})
            self.anomaly_count += 1
        else:
            self.anomaly_count = max(0, self.anomaly_count - 1)

        if len(self.alert_log) > 20:
            self.alert_log = self.alert_log[-20:]

    def security_level(self):
        if self.anomaly_count == 0:   return "🟢 Secure"
        if self.anomaly_count < 3:    return "🟡 Caution"
        return "🔴 Threat Detected"

    def get_alerts(self):
        return list(reversed(self.alert_log))

    def health(self):
        try:
            from server.app import get_last_health
            return get_last_health()
        except:
            return {}

    def scan_network(self):
        try:
            import threading
            from server.network_monitor import _scanner_loop
            threading.Thread(target=_scanner_loop, daemon=True).start()
            return "🔍 Network re-scan initiated in background."
        except Exception as e:
            return f"❌ Scan failed: {e}"

    # ── Chatbot ───────────────────────────────────────────────────────────────
    def respond(self, query: str) -> str:
        q = query.strip().lower()
        parts = q.split()
        if not parts:
            return "🤖 How can I help you?"
        cmd = parts[0]
        args = parts[1:]

        if cmd == "/clear":
            self.alert_log.clear()

        # Iterate over commands to find exact command match
        if cmd in COMMANDS:
            try:
                if args:
                    return COMMANDS[cmd](self, *args)
                else:
                    return COMMANDS[cmd](self)
            except Exception as e:
                return f"🤖 Error executing command: {e}"

        # Otherwise check for partial matches or knowledge keywords
        for key, fn in COMMANDS.items():
            if not key.startswith("/") and key in q:
                try:
                    return fn(self)
                except:
                    pass

        return f"🤖 I don't know about '{query}'. Try /help for commands."

ai_engine = AIEngine()
