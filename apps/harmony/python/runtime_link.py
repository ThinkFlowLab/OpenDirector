"""Fixed native launcher for an authenticated project page; accepts no commands."""
import json
import sys
from opendirector_local.harmony_connection import project_link

if __name__=='__main__':
    try:
        config=json.load(sys.stdin)
        if set(config)!={'cacheDir'}:raise ValueError('Invalid connection request')
        print(json.dumps(project_link(sys.argv[1],config['cacheDir'])),flush=True)
    except Exception as error:
        print(json.dumps({'code':getattr(error,'code',type(error).__name__)}),flush=True)
        sys.exit(1)
