"""Production Harmony composition of the existing workbench services.

No stage checks, controlled faults or sample projects are constructed here.
The original staged composition remains a development test fixture.
"""
from dataclasses import dataclass
from pathlib import Path

from .bootstrap import Runtime,create_runtime
from .harmony_paths import HarmonyApplicationPaths
from .platform import PrivatePosixHostPlatform
from .harmony_requests import RequestJournal
from .harmony_skills import RetainedSkills
from .harmony_credentials import HarmonyModelSettingsStore


class HarmonyHostPlatform(PrivatePosixHostPlatform):
    """Application-owned POSIX paths; the native shell owns the window."""


@dataclass(frozen=True)
class WorkbenchRuntime(Runtime):
    # Retained device requests are application state, not stage reports.
    requests: object = None


def create_workbench_runtime(files_dir,cache_dir,*,media_bundle,model_transport=None,credential_vault=None):
    paths=HarmonyApplicationPaths(files_dir,cache_dir)
    bundle=Path(media_bundle)
    # Use the original providers, generation adapters, model-specific inputs
    # and complete tool registry. Platform paths stay at this boundary.
    base=create_runtime(paths=paths,ffmpeg=str(bundle/'bin/ffmpeg'),ffprobe=str(bundle/'bin/ffprobe'),
                        model_transport=model_transport)
    # Replace only the device serialization port; all service/executor objects
    # retain the same shared ModelService instance and public configuration rules.
    base.models.store=HarmonyModelSettingsStore(base.models.store.path,vault=credential_vault)
    skills=RetainedSkills(base.skills,paths)
    base.agent_engine.skills=skills
    return WorkbenchRuntime(**{**base.__dict__,'skills':skills},
        requests=RequestJournal(paths.application_paths(),base.commands))
