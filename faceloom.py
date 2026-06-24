from __future__ import annotations

import argparse

from faceloom.server import run


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FaceLoom.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--open", action="store_true", help="Open the app in the default browser.")
    args = parser.parse_args()
    run(host=args.host, port=args.port, open_browser=args.open)


if __name__ == "__main__":
    main()
