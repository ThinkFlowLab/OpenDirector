"""Actual frame/pulse checks reject real shifts and accept frame-normalized cuts."""

from tests.support.artifacts import artifact_directory
from pathlib import Path
import json
import shutil
import subprocess
from uuid import uuid4
import pytest
from opendirector_local.media_alignment import inspect_clip_alignment
from tests.integration.test_harmony_media_4a import media_runtime,SOURCE
ROOT=Path(__file__).resolve().parents[2]


def process(args):return subprocess.run([str(x) for x in args],capture_output=True,check=True,timeout=60).stdout


@pytest.fixture(scope='module')
def samples(tmp_path_factory):
    root=tmp_path_factory.mktemp('timestamped-marker');ff=shutil.which('ffmpeg');fp=shutil.which('ffprobe');source=Path(__file__).resolve().parents[1]/'fixtures/harmony/stage/media/codec-fixtures/flash.webm'
    def trim(start,label):
        target=root/(label+'.webm');process([ff,'-v','error','-y','-threads','1','-filter_threads','1','-i',source,
            '-map','0:v:0','-vf',f'trim=start={start}:end={start+2},setpts=PTS-{start}/TB','-fps_mode','passthrough',
            '-c:v','libvpx-vp9','-crf','24','-b:v','0','-map','0:a:0','-af',f'atrim=start={start}:end={start+2},asetpts=PTS-{start}/TB',
            '-c:a','libopus','-b:a','160k','-threads','1',target]);return target
    exact=trim(.5,'exact');prior=trim(.467,'preceding-frame')
    shifted=root/'audio-delay.webm';process([ff,'-v','error','-y','-itsoffset','0.2','-i',exact,'-i',exact,'-map','1:v:0','-map','0:a:0','-c','copy',shifted])
    origin=root/'nonzero-origin.webm';process([ff,'-v','error','-y','-itsoffset','0.007','-i',exact,'-map','0','-c','copy',origin])
    missing=root/'no-flash.webm';process([ff,'-v','error','-y','-i',exact,'-vf','drawbox=x=0:y=0:w=40:h=40:color=black:t=fill','-c:v','libvpx-vp9','-crf','24','-b:v','0','-c:a','copy','-threads','1',missing])
    return ff,fp,source,dict(exact=exact,prior=prior,shifted=shifted,origin=origin,missing=missing)


@pytest.mark.parametrize('name,start,passes',[('exact',.5,True),('prior',.467,True),('origin',.5,True),('shifted',.5,False),('missing',.5,False)])
def test_timestamped_flash_audio_and_source_window(samples,name,start,passes):
    ff,fp,source,files=samples
    value=inspect_clip_alignment(process,ff,fp,source,files[name],dict(key='media.trim',sourceIn=round(start*1e6),sourceOut=round((start+2)*1e6),ticksPerSecond=1000000))
    assert value['passed']==passes,value
    if name=='prior':
        frame=process([ff,'-v','error','-i',files[name],'-ss','0.5','-frames:v','1','-vf','crop=20:20:0:0','-pix_fmt','rgb24','-f','rawvideo','-'])
        assert sum(frame)/len(frame)<220 # Old single-point check incorrectly fails.
    if name=='shifted':
        assert max(abs(e['avError']) for e in value['errors'])>.15
        assert value['firstAudioFrameTime']-value['outputClockOrigin']>.15
    if name=='missing':assert not value['flashStartsSeconds']
    folder=artifact_directory('harmony-4b-sync-fix');folder.mkdir(exist_ok=True)
    (folder/('marker-'+name+'.json')).write_text(json.dumps(value,indent=2)+'\n')


def test_failed_check_rechecks_original_successful_job_and_keeps_failure_history(media_runtime,monkeypatch):
    r=media_runtime;r.jobs.start();s=r.edit_validation;original=s._trim
    def prior_check(label):
        value=original(label)
        if label=='webm':raise RuntimeError('controlled prior single-point verification failure')
        return value
    monkeypatch.setattr(s,'_trim',prior_check);identity=str(uuid4());s.start(identity,lambda fn:fn());s.thread.join(180)
    before=s.read();assert before['report']['status']=='failed' and before['report']['checks'][-1]['name']=='trim-webm'
    pid=before['fixture']['projectId'];entry=before['report']['operations']['trim-webm'];jid=entry['receipt']['jobIds'][0]
    assert next(j for j in before['jobs'] if j['job']['id']==jid)['job']['status']=='succeeded'
    source=next(i['assetId'] for i in before['fixture']['items'] if i['key']=='webm');calls=[];run=r.processes.run
    def watch(args,*a,**kw):
        if '-y' in args and '-i' in args and args[args.index('-i')+1]==str(r.projects.store.directory(pid)/'assets'/source):calls.append(args)
        return run(args,*a,**kw)
    monkeypatch.setattr(r.processes,'run',watch);monkeypatch.setattr(s,'_trim',original)
    s.resume(identity,lambda fn:fn());s.thread.join(180);after=s.read()
    assert after['report']['passed'] and len(after['report']['checks'])==27,after
    assert not calls and after['report']['operations']['trim-webm']==entry
    assert after['fixture']['projectId']==pid and after['report']['requestId']==identity
    assert after['report']['reviewHistory'][0]['previousStatus']=='failed'
    assert 'single-point' in after['report']['reviewHistory'][0]['previousError']
    (artifact_directory('harmony-4b-sync-fix')/'original-result-review.json').write_text(json.dumps(dict(scope='development-original-job-reverification',deviceExecuted=False,originalJobId=jid,originalProjectId=pid,encodingRepeated=False,report=after),ensure_ascii=False,indent=2)+'\n')
