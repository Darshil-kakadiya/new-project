"""
NetShield LAN v2.0
Run this file to start the full system.
"""
import os

from server.app import socketio, app


APP_PORT = int(os.getenv("APP_PORT", "5050"))

if __name__ == "__main__":
    width = 42
    print("\n  ╔" + "═" * (width) + "╗")
    print(f"  ║ {'NetShield LAN v2.0':^{width-2}} ║")
    print(f"  ║ {'Open: http://localhost:' + str(APP_PORT):^{width-2}} ║")
    print(f"  ║ {'Login: admin / netshield':^{width-2}} ║")
    print("  ╚" + "═" * (width) + "╝\n")
    socketio.run(app, host="0.0.0.0", port=APP_PORT, debug=False, allow_unsafe_werkzeug=True)
