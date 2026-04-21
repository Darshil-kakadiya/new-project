"""
NetShield LAN v2.0
Run this file to start the full system.
"""
import os

from server.app import socketio, app


APP_PORT = int(os.getenv("APP_PORT", "5050"))

if __name__ == "__main__":
    import sys
    if sys.stdout.encoding.lower() != 'utf-8':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except:
            pass

    from server.file_transfer import get_local_ip
    lan_ip = get_local_ip()
    width = 42
    print("\n  ╔" + "═" * (width) + "╗")
    print(f"  ║ {'NetShield LAN v2.0':^{width-2}} ║")
    print(f"  ║ {'Local: http://localhost:' + str(APP_PORT):^{width-2}} ║")
    print(f"  ║ {'Mobile: http://' + lan_ip + ':' + str(APP_PORT):^{width-2}} ║")
    print(f"  ║ {'Login: admin / netshield':^{width-2}} ║")
    print("  ╚" + "═" * (width) + "╝\n")
    socketio.run(app, host="0.0.0.0", port=APP_PORT, debug=False, allow_unsafe_werkzeug=True)
