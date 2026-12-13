"""Windows process gate: start the tool only after the parent assigned our job.

The one-byte gate is read unbuffered so the remaining stdin belongs to FFmpeg.
EOF before assignment exits without starting any work, including on host death.
"""
import os
import subprocess
import sys


def main():
    if os.read(0, 1) != b'G' or len(sys.argv) < 2:
        return 125
    return subprocess.call(sys.argv[1:])


if __name__ == '__main__':
    raise SystemExit(main())
