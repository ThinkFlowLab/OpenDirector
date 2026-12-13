"""Harmony composition: durable projects, basic tools and the shared text Agent runtime."""
from dataclasses import dataclass,replace
from contextlib import contextmanager

from opendirector_contracts import ContractCatalog
from opendirector_contracts.catalog import builtin_node_definitions
from opendirector_backend import __version__
from opendirector_backend.modules.canvas.types import NodeTypeRegistry
from opendirector_backend.composition import create_storage_registry
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.infrastructure.files.projects import LinuxProjectFiles
from opendirector_backend.modules.projects.service import ProjectService
from .platform import PrivatePosixHostPlatform
from .harmony_paths import HarmonyApplicationPaths
from opendirector_backend.kernel.commands import CommandDispatcher
from opendirector_backend.modules.projects.commands import definitions as project_commands
from opendirector_backend.modules.projects.queries import ProjectQueries
from opendirector_backend.modules.assets.publication import AssetPublication
from opendirector_backend.infrastructure.files.assets import LinuxAssetFiles
from opendirector_backend.infrastructure.text_png_probe import TextPngMediaProbe
from opendirector_backend.modules.canvas.commands import definitions as canvas_commands
from opendirector_backend.modules.canvas.content import NodeContent
from opendirector_backend.kernel.commands import Rejection
from .harmony_publication import PublicationCheck
from .harmony_request_faults import RequestJournal,publication_boundaries
from opendirector_backend.infrastructure.processes import LinuxProcessRunner
from opendirector_backend.modules.assistant.storage import AgentStore
from opendirector_backend.modules.assistant.service import AgentService
from opendirector_backend.modules.assistant.tools import ToolRegistry
from opendirector_backend.modules.assistant.tool_bridge import ToolBridge

BASIC_AGENT_TOOLS = ('project_overview','node_search','node_read','node_history',
                     'asset_search','asset_read','node_create','text_save')
TASK_AGENT_TOOLS = ('job_list','job_get','await_jobs','job_cancel','job_reconcile','job_resume')
HARMONY_AGENT_TOOLS = BASIC_AGENT_TOOLS + TASK_AGENT_TOOLS


class HarmonyHostPlatform(PrivatePosixHostPlatform):
    """Uses verified POSIX file/lock primitives inside explicitly supplied sandbox roots."""


@dataclass(frozen=True)
class HostRuntime:
    paths: HarmonyApplicationPaths
    nodes: NodeTypeRegistry
    projects: ProjectService
    commands: CommandDispatcher
    queries: ProjectQueries
    publication_check: PublicationCheck
    requests: RequestJournal
    # Absent modules are absent capabilities, never success-returning substitutes.
    assets: object = None
    recycle: object = None
    jobs: object = None
    agent_engine: object = None
    processes: object = None
    assistant: object = None
    agent_tools: object = None
    agent_validation: object = None
    models: object = None
    text_agent: object = None
    skills: object = None
    context_validation: object = None
    generation: object = None
    admissions: object = None
    agent_recovery: object = None
    media_validation: object = None
    codec_validation: object = None
    thumbnails: object = None
    waveforms: object = None
    video_frames: object = None
    media_edits: object = None
    edit_validation: object = None
    media_faults: object = None
    timeline_validation: object = None
    playback_validation: object = None

    def health(self):
        return self.nodes.catalog.validate('urn:opendirector:contracts:v1:runtime#/$defs/HealthResponse', {
            'contractVersion':1, 'application':'OpenDirector', 'version':__version__, 'status':'ready',
            'platform':self.paths.platform, 'browserSupport':['arkweb']})


def create_host_runtime(files_dir, cache_dir, *, validation_faults=False, model_transport=None, media_bundle=None):
    paths = HarmonyApplicationPaths(files_dir, cache_dir)
    nodes = NodeTypeRegistry(ContractCatalog.shared_builtin(), builtin_node_definitions())
    store = SQLiteProjectStore(paths.application_paths().projects, create_storage_registry(nodes), LinuxProjectFiles())
    projects = ProjectService(store)
    processes=LinuxProcessRunner()
    probe=TextPngMediaProbe()
    if media_bundle is not None:
        from pathlib import Path
        from opendirector_backend.infrastructure.media_probe import FFprobeMediaProbe
        probe=FFprobeMediaProbe(str(Path(media_bundle)/'bin/ffprobe'),runner=processes,catalog=nodes.catalog)
    assets=AssetPublication(projects,nodes,LinuxAssetFiles(),probe)
    thumbnails=waveforms=video_frames=local_edits=media_faults=timelines=renders=None
    if media_bundle is not None:
        from opendirector_backend.infrastructure.media_thumbnail import FFmpegThumbnailExtractor
        from opendirector_backend.infrastructure.audio_waveform import FFmpegWaveformExtractor
        from opendirector_backend.modules.assets.thumbnails import MediaThumbnails
        from opendirector_backend.modules.assets.waveforms import AudioWaveforms
        from opendirector_backend.modules.media.video_frames import VideoFrames
        ffmpeg=str(Path(media_bundle)/'bin/ffmpeg');ffprobe=str(Path(media_bundle)/'bin/ffprobe')
        cache=paths.application_paths().cache
        thumbnails=MediaThumbnails(assets,FFmpegThumbnailExtractor(processes,executable=ffmpeg),cache/'thumbnails')
        waveforms=AudioWaveforms(assets,FFmpegWaveformExtractor(processes,executable=ffmpeg),cache/'waveforms')
        video_frames=VideoFrames(assets,processes,cache/'video-frames',ffmpeg=ffmpeg,ffprobe=ffprobe)
        assets.deletions.cleanup_hooks.extend([thumbnails.purge,waveforms.purge,video_frames.purge])
    content=NodeContent(projects,assets)
    publication_check=PublicationCheck(assets)
    from opendirector_backend.infrastructure.model_settings import ModelSettingsStore
    from opendirector_backend.modules.models.provider import builtin_providers, ProviderRegistry, OpenAIChatAdapter
    from opendirector_backend.modules.models.service import ModelService
    from opendirector_backend.modules.assistant.runtime import AgentRuntime
    providers=ProviderRegistry(replace(p,kinds=('text',),kind_urls=()) for p in builtin_providers().providers.values())
    models=ModelService(ModelSettingsStore(paths.application_paths().config/'models'/'settings.sqlite3'),
                        providers,OpenAIChatAdapter(providers,transport=model_transport),nodes.catalog)
    from opendirector_backend.modules.jobs.coordinator import JobCoordinator
    from opendirector_backend.modules.jobs.executors import Executors
    from opendirector_backend.modules.jobs.outputs import JobOutputs
    from opendirector_backend.modules.jobs.results import JobResults
    from opendirector_backend.modules.jobs.controls import JobControls
    from opendirector_backend.modules.jobs.queries import JobQueries
    from opendirector_backend.modules.jobs.acceptance import GenerationAcceptance
    from opendirector_backend.modules.models.generation import ModelGeneration
    from opendirector_backend.modules.models.text_generation import text_adapters
    from opendirector_backend.modules.canvas.generation import definitions as generation_commands
    from .harmony_request_faults import FAULT
    jobs=JobCoordinator(projects,assets,Executors(nodes.catalog),JobOutputs(projects,assets.files))
    generation=ModelGeneration(models,nodes.catalog,jobs,tuple(replace(a,input_kinds=('text',),
        model_inputs=lambda _config:['text']) for a in text_adapters(models)))
    admissions=GenerationAcceptance(projects,assets,nodes,generation,
        accepting=lambda:jobs.accepting,notify=jobs.notify,validate_profile=jobs.validate_admission)
    generation.acceptance=admissions;jobs.executors=generation.executors()
    jobs.output_consumer=JobResults(projects,assets,jobs.outputs,resolve_model=admissions.admissions.resolve)
    if media_bundle is not None:
        from opendirector_backend.modules.media.admission import MediaEdits
        from opendirector_backend.modules.media.execution import LocalMediaExecution
        from opendirector_backend.modules.media.results import MediaJobResults
        from .harmony_media_faults import MediaValidationFaults
        media_faults=MediaValidationFaults(processes) if validation_faults else None
        executor=LocalMediaExecution(projects,assets,media_faults or processes,ffmpeg=ffmpeg,ffprobe=ffprobe).profile()
        if media_faults:executor=media_faults.decorate(executor)
        local_edits=MediaEdits(projects,assets,jobs,video_frames)
        from opendirector_backend.modules.timeline.execution import TimelineExecution
        from opendirector_backend.modules.timeline.service import Timelines
        from opendirector_backend.modules.timeline.render import TimelineRenders
        from opendirector_backend.infrastructure.motion_frames import HarmonyMotionFrames
        from opendirector_backend.infrastructure.motion_font import MotionFont
        motion_frames=HarmonyMotionFrames(assets,paths.application_paths().data/'motion-frames')
        motion_frames.font=MotionFont(Path(media_bundle)/'fonts/NotoSansCJKsc-Regular.otf')
        timeline_executor=TimelineExecution(projects,assets,media_faults or processes,video_frames,motion_frames=motion_frames,ffmpeg=ffmpeg,ffprobe=ffprobe).profile()
        if media_faults:timeline_executor=media_faults.decorate(timeline_executor)
        timelines=Timelines(projects,assets,nodes)
        renders=TimelineRenders(projects,assets,jobs,motion_frames)
        jobs.executors=generation.executors((executor,timeline_executor))
        jobs.output_consumer=MediaJobResults(projects,assets,jobs.outputs,resolve_model=admissions.admissions.resolve,types=nodes,timeline_basis=renders.basis)
    jobs.controls=JobControls(jobs)
    create=next(d for d in canvas_commands(nodes) if d.name=='node.create')
    def create_supported(tx,command):
        kinds={'text','image','audio','video'} if media_bundle is not None else {'text','image'}
        if command['payload']['kind'] not in kinds:
            raise Rejection('CAPABILITY_UNAVAILABLE','该节点类型尚未安装',recovery='none')
        return create.handler(tx,command)
    @contextmanager
    def publication_guard(command):
        publication_check.ensure(command['projectId'])
        yield
    definitions=[*project_commands(),replace(create,handler=create_supported),*generation_commands(generation),*jobs.controls.definitions()]
    if timelines:
        definitions.extend(timelines.definitions())
        definitions.extend(media_faults.admission(d) if media_faults else d for d in renders.definitions())
    if local_edits:
        definitions.extend(media_faults.admission(d) if media_faults else d for d in local_edits.definitions())
        definitions.extend(d for d in canvas_commands(nodes) if d.name=='node.set_lock')
    for definition in admissions.definitions():
        if validation_faults:
            original=definition
            def accept_held(tx,command,prepared):
                result=original.handler(tx,command,prepared)
                if FAULT.get()=='hold_task_after_accept' and result.outcome=='accepted':
                    job=tx.get('jobs',result.job_ids[0])
                    tx.update('jobs',{**job,'revision':job['revision']+1,'dispatch':{'state':'held','reason':'resume_required'}},job['revision'])
                return result
            definition=replace(definition,handler=accept_held)
        definitions.append(definition)
    definitions.extend(replace(d,guard=publication_guard) for d in content.definitions()
                       if d.name in {'node.save_text','node.import_file'} or local_edits and d.name=='node.select_result')
    if validation_faults:definitions=[publication_boundaries(d) for d in definitions]
    commands=CommandDispatcher(projects,definitions)
    queries=ProjectQueries(projects,commands,content=content,types=nodes,assets=assets,jobs=JobQueries(jobs),generation=generation,video_frames=video_frames)
    requests=RequestJournal(paths.application_paths(),commands,validation_faults=validation_faults)
    assistant=AgentService(AgentStore(paths.application_paths().data/'assistant'/'runs.sqlite3',nodes.catalog),projects)
    registry=ToolRegistry(nodes.catalog,tool_names=HARMONY_AGENT_TOOLS,node_create_kinds={'text'})
    tools=ToolBridge(assistant,queries,commands,assets,nodes,registry=registry)
    from opendirector_backend.modules.skills.storage import SkillStore
    from opendirector_backend.modules.skills.service import SkillLibrary
    from opendirector_backend.modules.skills.builtin import builtin_skills
    skills=SkillLibrary(SkillStore(paths.application_paths().data/'skills'/'library.sqlite3'),nodes.catalog,builtins=builtin_skills())
    from .harmony_skills import RetainedSkills
    skills=RetainedSkills(skills,paths)
    from .harmony_context import ContextValidation
    context_validation=ContextValidation(assistant,paths) if validation_faults else None
    engine=AgentRuntime(assistant,tools,models,skills=skills,
                        context_options=context_validation.options if context_validation else None)
    runtime=HostRuntime(paths,nodes,projects,commands,queries,publication_check,requests,
                        assets=assets,processes=processes,assistant=assistant,agent_tools=tools,
                        models=models,agent_engine=engine,skills=skills,context_validation=context_validation,
                        jobs=jobs,generation=generation,admissions=admissions,thumbnails=thumbnails,waveforms=waveforms,
                        video_frames=video_frames,media_edits=local_edits,media_faults=media_faults)
    from .harmony_agent import TextAgentApplication
    runtime=replace(runtime,text_agent=TextAgentApplication(runtime))
    from .harmony_recovery import AgentRecovery
    runtime=replace(runtime,agent_recovery=AgentRecovery(runtime))
    if validation_faults:
        from .harmony_agent_validation import AgentValidation
        runtime=replace(runtime,agent_validation=AgentValidation(runtime))
    if media_bundle is not None:
        from .harmony_media import MediaFoundation
        runtime=replace(runtime,media_validation=MediaFoundation(runtime,media_bundle))
        from .harmony_codecs import CodecValidation
        runtime=replace(runtime,codec_validation=CodecValidation(runtime,media_bundle))
        from .harmony_media_edits import MediaEditValidation
        runtime=replace(runtime,edit_validation=MediaEditValidation(runtime,media_bundle))
        from .harmony_timeline import TimelineValidation
        runtime=replace(runtime,timeline_validation=TimelineValidation(runtime,media_bundle))
        from .harmony_playback import PlaybackValidation
        runtime=replace(runtime,playback_validation=PlaybackValidation(runtime,media_bundle))
    return runtime
