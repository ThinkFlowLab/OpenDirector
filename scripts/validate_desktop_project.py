"""Validate a closed project copy on the native OS without modifying its source."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import time
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New isolated directory, must not exist')
    parser.add_argument('--web-dir', type=Path, required=True)
    args = parser.parse_args()
    source, output = args.source_project.resolve(), args.output.absolute()
    database = source / 'project.sqlite3'
    if not database.is_file():raise ValueError('Expected a closed OpenDirector project directory')
    if source == output or source in output.parents:raise ValueError('Validation output cannot be inside the source project')
    original = sha256(database.read_bytes()).hexdigest()
    output.mkdir(parents=True, exist_ok=False)
    projects = output / 'projects'
    shutil.copytree(source, projects / source.name)
    os.environ['OPENDIRECTOR_APP_HOME'] = str(output / 'app')
    os.environ['OPENDIRECTOR_PROJECTS_DIR'] = str(projects)
    from opendirector_local.bootstrap import create_runtime
    runtime = create_runtime()
    try:
        state = runtime.projects.read(source.name)
        assert state['project']['id'] == source.name
        for asset in state['assets']:
            digest = sha256()
            content = runtime.assets.open_content(source.name, asset['id'])
            try:
                for block in content.chunks():digest.update(block)
            finally:content.close()
            assert 'sha256:' + digest.hexdigest() == asset['fingerprint']
        timeline = next(node for node in state['nodes'] if node['kind'] == 'timeline')
        runtime.motion_frames.configure(args.web_dir.resolve())
        assert runtime.motion_frames.available(), 'Native frame renderer unavailable'
        before = {asset['id']: asset['fingerprint'] for asset in state['assets']}
        value = runtime.queries.execute(dict(contractVersion=1, projectId=source.name,
                    query='timeline.get', payload=dict(nodeId=timeline['id'])))
        runtime.jobs.start()
        receipt = runtime.commands.submit(dict(contractVersion=1, projectId=source.name,
            operationId=str(uuid4()), command='timeline.render', expectedVersions=value['expectedVersions'],
            payload=dict(nodeId=timeline['id'], delivery='download')))
        assert receipt['outcome'] == 'accepted', receipt
        identity = receipt['jobIds'][0]
        deadline = time.monotonic() + 180
        while True:
            latest = runtime.projects.read(source.name)
            job = next(row for row in latest['jobs'] if row['id'] == identity)
            if job['status'] in {'succeeded', 'failed', 'interrupted', 'cancelled'}:break
            assert time.monotonic() < deadline, job
            time.sleep(.1)
        assert job['status'] == 'succeeded', job
        assert before == {asset['id']: asset['fingerprint'] for asset in latest['assets']}
        service = runtime.jobs.output_consumer.downloads
        content = service.open(source.name, identity, job['delivery']['file']['token'])
        try:
            with (output / 'timeline.mp4').open('xb') as target:
                for block in content.chunks():target.write(block)
        finally:content.close()
        assert sha256(database.read_bytes()).hexdigest() == original, 'Source project was modified'
        report = dict(platform=sys.platform, projectId=source.name, projectDirectory=str(projects / source.name),
                      sourceAssetsVerified=len(before), jobsBefore=len(state['jobs']), jobsAfter=len(latest['jobs']),
                      outputBytes=(output / 'timeline.mp4').stat().st_size, sourceUnchanged=True, passed=True)
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
    finally:
        runtime.agent_engine.close();runtime.jobs.stop();runtime.archives.close()
        runtime.processes.shutdown();runtime.projects.close_all()


if __name__ == '__main__':
    main()
