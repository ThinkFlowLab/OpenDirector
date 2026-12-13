"""Contention, cancellation and atomic resource combinations, without model I/O."""
import asyncio
from threading import Event,Thread
from time import monotonic,sleep

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.jobs.resources import Resources,SchedulingPolicy,CURRENT_OWNER


def test_atomic_combination_does_not_hold_half_a_reservation_and_nested_owner_reuses_it():
    r=Resources();one=r.try_acquire({'frames':1},'one')
    assert r.try_acquire({'frames':1,'heavy':1},'two') is None
    assert r.used['heavy']==0
    with r.scope({'frames':1},owner='one'):
        assert r.used['frames']==1
    one.close()
    with r.scope({'frames':1,'heavy':1},owner='two'):
        assert r.used['frames']==r.used['heavy']==1
    assert not any(r.used.values())


def test_wait_is_cancellable_does_not_leak_and_independent_resources_can_proceed():
    r=Resources();stop=Event();entered=Event();errors=[]
    lease=r.try_acquire({'frames':1},'export')
    def check():
        entered.set()
        if stop.is_set():raise RuntimeError('cancelled')
    def wait():
        try:
            with r.scope({'frames':1},owner='probe',check=check):pytest.fail('must wait')
        except RuntimeError as e:errors.append(str(e))
    t=Thread(target=wait);t.start();assert entered.wait(2)
    with r.scope({'model':1},owner='text'):assert r.used['model']==1
    stop.set();t.join(2);assert not t.is_alive() and errors==['cancelled']
    assert not r.waiters and r.observation('probe')['resourceWaitMilliseconds']>0
    lease.close();assert not any(r.used.values())


def test_async_model_limit_is_shared_between_loops_and_cancelled_waiter_leaves_no_lease():
    r=Resources(SchedulingPolicy(model_requests=1));ready=Event();release=Event()
    def worker():
        with r.model({'connectionId':'one'},owner='job'):
            ready.set();assert release.wait(3)
    t=Thread(target=worker);t.start();assert ready.wait(2)
    async def other():
        async def blocked():
            async with r.async_model({'connectionId':'two'},owner='chat'):pytest.fail('must wait')
        task=asyncio.create_task(blocked());await asyncio.sleep(.1);task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
    asyncio.run(other());assert not r.waiters
    release.set();t.join(2);assert not any(r.used.values())


def test_same_connection_limit_is_shared_across_model_configurations():
    r=Resources(SchedulingPolicy(connection_requests=1))
    with r.model({'connectionId':'shared','modelName':'a'},owner='one'):
        from opendirector_backend.modules.jobs.resources import connection_key
        key=connection_key({'connectionId':'shared','modelName':'b'})
        assert r.try_acquire({'model':1,'model:'+key:1},'two') is None
        with r.model({'connectionId':'other','modelName':'b'},owner='three'):
            assert r.used['model']==2


def test_shutdown_wakes_capacity_wait_without_running_work():
    r=Resources();held=r.try_acquire({'heavy':1},'one');errors=[];started=Event()
    def wait():
        try:
            with r.scope({'heavy':1},owner='two',check=started.set):pytest.fail('must not run')
        except ContractError as e:errors.append(e.code)
    t=Thread(target=wait);t.start();assert started.wait(2);r.stop();t.join(2);held.close()
    assert errors==['HOST_STOPPING'] and not r.waiters and not any(r.used.values())


def test_wait_timeout_preserves_the_other_owners_reservation():
    r=Resources();lease=r.try_acquire({'frames':1},'one')
    with pytest.raises(ContractError,match='RESOURCE_WAIT_TIMEOUT'):
        with r.scope({'frames':1},owner='two',timeout=.05):pytest.fail('must wait')
    assert r.used['frames']==1 and not r.waiters
    lease.close();lease.close();assert r.used['frames']==0


def test_read_only_outputs_do_not_compete_with_source_writes_and_streaming_reserves_both_resources():
    from opendirector_backend.modules.jobs.scheduling import requirements
    def declaration(kind,config):
        return requirements(dict(kind=kind,projectId='p',targetNodeId='n'),dict(configuration=config))
    assert declaration('media_edit',dict(operation=dict(key='media.trim'))).writes==(('p','n'),)
    assert not declaration('media_edit',dict(operation=dict(key='video.extract_frames'))).writes
    assert not declaration('motion_render',dict(output=dict(delivery='video_node'))).writes
    assert declaration('motion_render',dict(output=dict(delivery='video_node'))).resources=={'frames':1,'heavy':1}
    assert declaration('motion_inspect',{}).resources=={'frames':1}
    config=dict(model=dict(adapterKey='minimax-video-v2',settingsBinding=dict(connectionId='c')))
    assert len(declaration('generation',config).remote)==2


def test_connection_rate_is_separate_from_concurrency_and_nested_request_is_not_charged_twice():
    from opendirector_backend.modules.jobs.resources import connection_key
    r=Resources(SchedulingPolicy(request_interval_seconds=.08));key='model:'+connection_key({'connectionId':'shared'})
    lease=r.try_acquire({'model':1,key:1},'one');assert lease
    nested=r.try_acquire({'model':1,key:1},'one');assert nested;nested.close();lease.close()
    assert r.try_acquire({'model':1,key:1},'two') is None
    sleep(.09);lease=r.try_acquire({'model':1,key:1},'two');assert lease;lease.close()


def test_working_memory_and_disk_reservations_are_shared_and_combinations_are_atomic():
    r=Resources(SchedulingPolicy(working_memory_mb=1024))
    lease=r.try_acquire({'frames':1,'heavy':1},'export');assert lease
    assert r.used['memory']==896 and r.used['workspace']==1024
    other=r.try_acquire({'transfer':1},'download');assert other
    model=r.try_acquire({'model':1},'model');assert model
    assert r.used['memory']==1024
    assert r.try_acquire({'model':1},'another') is None
    model.close();other.close();lease.close();assert not any(r.used.values())


def test_older_frame_waiter_gets_a_turn_before_later_probes_and_cancel_removes_its_ticket():
    r=Resources();busy=r.try_acquire({'frames':1},'busy')
    assert r.step({'frames':1,'heavy':1},'export') is None
    assert r.step({'frames':1},'probe') is None
    busy.close();assert r.step({'frames':1},'probe') is None
    export=r.step({'frames':1,'heavy':1},'export');assert export
    export.close();r.forget('probe')
    next_=r.step({'frames':1},'next');assert next_;next_.close()
    assert not r.waiters and not any(r.used.values())


def test_frame_extraction_registration_cannot_deadlock_behind_a_timeline_waiter():
    from opendirector_backend.modules.jobs.scheduling import requirements
    needs = requirements(dict(kind='motion_render',projectId='p',targetNodeId='n'),
                         dict(configuration=dict(output=dict(delivery='image_node')))).resources
    r = Resources()
    lease = r.try_acquire(needs, 'image-output')
    assert lease is not None
    entered, completed = Event(), Event()
    errors = []
    def timeline():
        try:
            with r.scope({'frames':1,'heavy':1},owner='timeline',check=entered.set,timeout=2):
                completed.set()
        except Exception as error:errors.append(error)
    thread = Thread(target=timeline)
    thread.start()
    try:
        assert entered.wait(1)
        # Formal PNG metadata verification must reuse the reservation even with
        # the older timeline ticket in front of it, rather than wait for itself.
        with r.scope({'heavy':1},owner='image-output',timeout=.1):
            assert not completed.is_set()
    finally:
        lease.close()
        thread.join(3)
    assert completed.is_set() and not errors and not thread.is_alive()
    assert not any(r.used.values()) and not r.waiters
