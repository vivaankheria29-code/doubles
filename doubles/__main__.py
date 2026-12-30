import argparse
import logging
import socket
import threading
import webbrowser
from pathlib import Path

import uvicorn

from .app import create_app
from .grouping import DEFAULT_THRESHOLD
from .library import Library
from .vision import FaceEngine


def lan_address() -> str:
    """This computer's address on the local network. Sends no traffic."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main():
    p = argparse.ArgumentParser(prog="doubles", description="Sort photos by person and hand them out.")
    p.add_argument("--private", action="store_true",
                   help="only this computer can connect; nobody on your network can")
    p.add_argument("--lan", action="store_true", help=argparse.SUPPRESS)  # now the default
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--data", type=Path, default=Path("data"), help="where photos are kept (default: ./data)")
    p.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                   help="how alike two faces must be to count as one person; "
                        "raise it if people get mixed, lower it if they get split (default: %(default)s)")
    p.add_argument("--no-browser", action="store_true", help="don't open the browser")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    root = args.data.resolve()
    library = Library(root, lambda: FaceEngine(root / "models"), args.threshold)
    local = f"http://localhost:{args.port}"
    network = not args.private

    def base() -> str:  # looked up each time, since laptops change networks
        return f"http://{lan_address()}:{args.port}" if network else local

    print(f"\n  Doubles is running at {local}")
    if network:
        print({"full": f"  Anyone on your network can use it at {base()}\n",
               "view": f"  Anyone on your network can view and download photos at {base()}\n",
               "off": "  Other devices can't connect. Change that with the Wi-Fi button in Doubles.\n",
               }[library.network_mode()])
    else:
        print("  Only this computer can connect.\n")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [local]).start()
    uvicorn.run(create_app(library, base, network), host="0.0.0.0" if network else "127.0.0.1",
                port=args.port, log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
