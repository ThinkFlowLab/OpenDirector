import argparse
import json
from pathlib import Path
import sys

from opendirector_contracts import ContractError

from . import __version__
from .bootstrap import create_runtime
from .host import run_host
from opendirector_connection.discovery import local_url


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the local OpenDirector workbench")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--check", action="store_true", help="Check composition without binding a port")
    parser.add_argument("--port", type=int, default=0,help='0 chooses an available loopback port')
    parser.add_argument('--open',action='store_true',help='Open the browser using a one-time local session link')
    parser.add_argument('--dev-origin',action='append',default=[],help='Explicit loopback development origin')
    parser.add_argument("--web-dir", type=Path, help="Serve a built web directory")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        if args.check:
            runtime = create_runtime()
            print(json.dumps({"health": runtime.health(), "capabilities": runtime.capabilities.describe()}, ensure_ascii=False))
            return 0
        origins=[local_url(origin) for origin in args.dev_origin]
        result=run_host(port=args.port,web_directory=args.web_dir,open_browser=args.open,dev_origins=origins)
        print(json.dumps(result,ensure_ascii=False))
        return 0
    except ContractError as error:
        print(json.dumps({"code": error.code, "message": error.message}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
