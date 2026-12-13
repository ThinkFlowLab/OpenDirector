"""One isolated resource observation per FFmpeg encode, owned by the host runner.

The wrapper and codec child remain in the runner's process group for cancellation.
No shell, network, model, or project writes are performed here.
"""
import json
import platform
import resource
import subprocess
import sys
import time

def main():
    started=time.monotonic()
    child=subprocess.run(sys.argv[1:],capture_output=True,check=False)
    usage=resource.getrusage(resource.RUSAGE_CHILDREN)
    print(json.dumps(dict(returncode=child.returncode,elapsedMs=round(1000*(time.monotonic()-started)),
        userSeconds=usage.ru_utime,systemSeconds=usage.ru_stime,ruMaxRssRaw=usage.ru_maxrss,
        rssUnit='KiB' if platform.system()=='Linux' else 'platform-defined (compare on same device)',
        memoryScope='isolated FFmpeg child high-water; excludes UI and host',
        error=child.stderr.decode(errors='replace')[-3000:])))
if __name__=='__main__':main()
