"""Run the same provider stream regressions in the actual Harmony composition."""
import shutil
import pytest
from opendirector_local.harmony_workbench import create_workbench_runtime
from packages.backend.tests.test_agent_stream_batches import (
    test_exact_batches_and_original_arguments_survive_provider_fragmentation,
    test_sdk_receives_no_partial_tools_or_uncommitted_batch,
    test_fragmented_batch_stop_and_saved_batch_resume_preserve_identity,
)


@pytest.fixture
def batch_runtime(tmp_path):
    for name in ['files','cache','media/bin']:(tmp_path/name).mkdir(parents=True)
    for name in ['ffmpeg','ffprobe']:(tmp_path/'media/bin'/name).symlink_to(shutil.which(name))
    from tests.fixtures.harmony.credentials import MemoryVault
    r=create_workbench_runtime(tmp_path/'files',tmp_path/'cache',media_bundle=tmp_path/'media',credential_vault=MemoryVault())
    try:yield r
    finally:
        r.agent_engine.close();r.jobs.stop();r.archives.close();r.processes.shutdown();r.projects.close_all()
