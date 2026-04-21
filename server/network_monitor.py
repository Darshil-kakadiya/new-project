import psutil
import socket
import time
import threading
import random

try:
    from scapy.all import ARP, Ether, srp
    SCAPY_AVAILABLE = True
except:
    SCAPY_AVAILABLE = False

from server.file_transfer import discover_devices, get_local_ip

# ─── Bandwidth ────────────────────────────────────────────────────────────────
_prev_io = psutil.net_io_counters()
_prev_time = time.time()
_speed_lock = threading.Lock()
_current_speed = {"upload": 0.0, "download": 0.0}

def _speed_sampler():
    global _prev_io, _prev_time
    while True:
        time.sleep(1)
        now = psutil.net_io_counters()
        elapsed = time.time() - _prev_time
        with _speed_lock:
            _current_speed["upload"]   = (now.bytes_sent - _prev_io.bytes_sent) / elapsed / 1024 / 1024
            _current_speed["download"] = (now.bytes_recv - _prev_io.bytes_recv) / elapsed / 1024 / 1024
        _prev_io   = now
        _prev_time = time.time()

threading.Thread(target=_speed_sampler, daemon=True).start()


def get_bandwidth():
    with _speed_lock:
        return dict(_current_speed)


# ─── Device Discovery ─────────────────────────────────────────────────────────
_known_devices = {}
_device_lock   = threading.Lock()


import json
import os
import requests

_CACHE_FILE = "server/mac_cache.json"

def load_cache():
    if os.path.exists(_CACHE_FILE):
        try:
            with open(_CACHE_FILE, "r") as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_cache(cache):
    try:
        with open(_CACHE_FILE, "w") as f:
            json.dump(cache, f)
    except:
        pass

_MAC_CACHE = load_cache()

def load_oui(file_path="server/oui.txt"):
    oui_dict = {}
    if not os.path.exists(file_path):
        return oui_dict
    with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if "(hex)" in line:
                parts = line.split("(hex)")
                prefix = parts[0].strip().replace("-", ":").lower()
                vendor = parts[1].strip()
                oui_dict[prefix] = vendor
    return oui_dict

_OUI_DB = load_oui()

def get_vendor(mac):
    mac = mac.lower()
    if mac in _MAC_CACHE:
        return _MAC_CACHE[mac]

    try:
        prefix = mac[:8].lower()   # first 3 bytes

        # check locally administered bit
        first_byte = int(mac.split(":")[0], 16)
        if first_byte & 2:
            vendor = "Private / Random MAC"
        else:
            vendor = _OUI_DB.get(prefix)
            
            # API Fallback if not in OUI database
            if not vendor or vendor == "Unknown Vendor":
                try:
                    resp = requests.get(f"https://api.macvendors.com/{mac}", timeout=2)
                    if resp.status_code == 200:
                        vendor = resp.text.strip()
                    else:
                        vendor = "Unknown Vendor"
                except:
                    vendor = "Unknown Vendor"

        _MAC_CACHE[mac] = vendor
        save_cache(_MAC_CACHE)
        return vendor
    except Exception:
        return "Unknown Vendor"

def create_device(ip, mac, first_seen=None):
    if first_seen is None:
        first_seen = int(time.time())
        
    vendor = get_vendor(mac)

    dtype = "Unknown"
    icon = "❓"

    v = vendor.lower()

    if any(x in v for x in ["apple", "samsung", "xiaomi", "oppo", "vivo"]):
        dtype = "Mobile"
        icon = "📱"
    elif any(x in v for x in ["hp", "dell", "lenovo", "intel", "asus"]):
        dtype = "Computer"
        icon = "💻"
    elif any(x in v for x in ["canon", "epson", "printer"]):
        dtype = "Printer"
        icon = "🖨️"
    elif any(x in v for x in ["cisco", "tp-link", "netgear", "huawei"]):
        dtype = "Network"
        icon = "🌐"
    else:
        last = int(ip.split(".")[-1])
        if last == 1:
            dtype = "Router"
            icon = "🌐"
        elif last < 20:
            dtype = "Server"
            icon = "🖥️"
        else:
            dtype = "Device"
            icon = "📡"

    return {
        "ip": ip,
        "mac": mac,
        "vendor": vendor,
        "type": dtype,
        "icon": icon,
        "status": "🟢 Online",
        "first_seen": first_seen
    }


def _probe_service(ip, port=9092):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.1)  # fast probe
        s.connect((ip, port))
        s.close()
        return True
    except:
        return False

def _scan_arp(subnet: str):
    if not SCAPY_AVAILABLE:
        return _mock_devices()
    try:
        pkt = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=subnet)
        ans, _ = srp(pkt, timeout=2, verbose=0)
        found = {}
        for _, r in ans:
            ip, mac = r.psrc, r.hwsrc
            first_seen = _known_devices.get(mac, {}).get("first_seen", int(time.time()))
            dev = create_device(ip, mac, first_seen)
            if _probe_service(ip):
                dev["status"] = "🟢 P2P Active"
            else:
                dev["status"] = "🔵 Web-Only"
            found[mac] = dev
        return found
    except Exception as e:
        return _mock_devices()


def _mock_devices():
    return {
        "00:11:22:33:44:01": create_device("192.168.1.1", "00:11:22:33:44:01", int(time.time())-300),
        "80:86:f2:2f:d2:8a": create_device("192.168.1.102", "80:86:f2:2f:d2:8a", int(time.time())-120),
        "e2:45:96:cd:97:5a": create_device("192.168.1.105", "e2:45:96:cd:97:5a", int(time.time())-60),
    }


def _scan_arp(subnet: str):
    """Perform a layer-2 ARP scan to find all active hardware on the network."""
    if not SCAPY_AVAILABLE:
        return {}
    try:
        pkt = Ether(dst="ff:ff:ff:ff:ff:ff") / ARP(pdst=subnet)
        ans, _ = srp(pkt, timeout=2, verbose=0)
        found = {}
        for _, r in ans:
            found[r.psrc] = r.hwsrc
        return found
    except:
        return {}

def _auto_subnet():
    """Detects the local /24 subnet, prioritizing physical interfaces and ignoring virtual ones."""
    try:
        # 1. Try finding the default interface with a gateway first (socket method)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
        
        if local_ip and not local_ip.startswith("127."):
            parts = local_ip.rsplit(".", 1)
            return f"{parts[0]}.0/24"
    except:
        pass

    try:
        # 2. Fallback: Search interfaces, skipping known virtual prefixes
        import psutil
        addrs = psutil.net_if_addrs()
        skip_prefixes = ["vbox", "vmnet", "vEthernet", "wsl", "tailscale", "zerotier", "docker"]
        
        for name, snics in addrs.items():
            if any(p.lower() in name.lower() for p in skip_prefixes):
                continue
                
            for snic in snics:
                if snic.family == socket.AF_INET and not snic.address.startswith("127."):
                    ip = snic.address
                    parts = ip.rsplit(".", 1)
                    return f"{parts[0]}.0/24"
    except:
        pass

    return "192.168.1.0/24"

def _scanner_loop():
    global _known_devices
    subnet = _auto_subnet()
    while True:
        try:
            # 1. ARP Scan (Finds EVERYTHING)
            arp_results = _scan_arp(subnet)
            
            # 2. TCP Discovery (Finds NetShield Nodes)
            p2p_list = discover_devices()
            p2p_ips = {d["ip"]: d for d in p2p_list}
            
            combined = {}
            
            # Process P2P nodes first (higher priority metadata)
            for ip, p2p_dev in p2p_ips.items():
                is_local = "Local" in p2p_dev["status"]
                mac = arp_results.get(ip, f"TCP-SCAN-{ip.split('.')[-1]}")
                
                combined[mac] = {
                    "ip": ip,
                    "mac": mac,
                    "vendor": get_vendor(mac) if not is_local else "Host Station",
                    "type": p2p_dev["type"],
                    "icon": "🛡️" if is_local else ("📱" if p2p_dev["type"] == "Mobile" else "💻"),
                    "status": p2p_dev["status"], # Includes 🟢 Online or 🟢 Local
                    "first_seen": time.time()
                }

            # Add discovered devices from ARP that aren't yet in our P2P list
            for ip, mac in arp_results.items():
                if mac not in combined:
                    dev = create_device(ip, mac)
                    dev["status"] = "🔵 Web-Only" # Standard device on network
                    combined[mac] = dev

            with _device_lock:
                _known_devices = combined
        except Exception as e:
            print(f"[Monitor] Loop Error: {e}")
            
        time.sleep(15)

threading.Thread(target=_scanner_loop, daemon=True).start()


def get_devices():
    with _device_lock:
        return list(_known_devices.values())


# ─── System Stats ─────────────────────────────────────────────────────────────
def get_system_stats():
    cpu    = psutil.cpu_percent(interval=None)
    ram    = psutil.virtual_memory().percent
    return {"cpu": cpu, "ram": ram}
