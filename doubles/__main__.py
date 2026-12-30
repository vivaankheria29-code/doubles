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
    p.add_argument("--lan", action="store_true",
                   help="let people on your network open the share links you create")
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
    base = f"http://{lan_address()}:{args.port}" if args.lan else local
    print(f"\n  Doubles is running at {local}")
    print(f"  Share links work for anyone on your network, at {base}\n" if args.lan else
          "  Share links only open on this computer. Start with --lan to share on your network.\n")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [local]).start()
    uvicorn.run(create_app(library, base, args.lan), host="0.0.0.0" if args.lan else "127.0.0.1",
                port=args.port, log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
