#!/usr/bin/env python3
"""Container health check: /api/health requires the local application header."""
import json
import os
import sys
import urllib.request

port = os.environ.get("OPENDIRECTOR_PORT", "8000")
request = urllib.request.Request(
    f"http://127.0.0.1:{port}/api/health",
    headers={"X-OpenDirector-Request": "1"},
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    with opener.open(request, timeout=4) as response:
        payload = json.load(response)
        if response.status != 200 or payload != {"status": "ok"}:
            raise ValueError(f"unexpected health response: {response.status} {payload!r}")
except Exception as error:  # noqa: BLE001 - report any health-check failure
    print(f"OpenDirector health check failed: {error}", file=sys.stderr)
    sys.exit(1)
