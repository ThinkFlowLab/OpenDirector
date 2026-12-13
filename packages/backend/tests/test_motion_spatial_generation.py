import pytest
from tests.support.spatial_samples import sample
from .test_motion import runtime
from .test_motion_stage4_frames import desktop
from .test_motion_generation_probe import execute


@pytest.mark.parametrize('kind',['parallax','orbit','points','shader'])
def test_spatial_candidates_are_probed_without_becoming_formal_assets(runtime,kind):
    r=runtime;_,job=execute(r,sample(kind),desktop(r))
    state=job['checkpoint']['motionGeneration']
    assert job['status']=='interrupted' and state['stage']=='publishing',job
    assert state['evidence']['passed'] and state['evidence']['candidateFingerprint']==state['candidate']['fingerprint']
    assert state['evidence']['frames'][0]==0 and state['evidence']['frames'][-1]==239
    assert len(state['rounds'])==1
