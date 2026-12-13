"""Select concrete implementations at the application boundary."""
from dataclasses import dataclass
import os
from pathlib import Path
import sys

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import builtin_node_definitions
from opendirector_backend import __version__
from opendirector_backend.capabilities import CapabilityCatalog, RUNTIME
from opendirector_backend.infrastructure.files.paths import ApplicationPathProvider, desktop_paths
from opendirector_backend.modules.canvas.types import NodeTypeRegistry
from opendirector_backend.modules.canvas.editors import builtin_document_editors
from opendirector_backend.composition import create_storage_registry
from opendirector_backend.infrastructure.project_store import SQLiteProjectStore
from opendirector_backend.modules.projects.service import ProjectService
from opendirector_backend.modules.projects.queries import ProjectQueries
from opendirector_backend.kernel.commands import CommandDispatcher
from opendirector_backend.modules.projects.commands import definitions as project_commands
from opendirector_backend.infrastructure.media_probe import FFprobeMediaProbe
from opendirector_backend.modules.assets.publication import AssetPublication
from opendirector_backend.modules.assets.commands import definitions as asset_commands
from opendirector_backend.modules.canvas.commands import definitions as canvas_commands
from opendirector_backend.modules.canvas.references import definitions as reference_commands
from opendirector_backend.modules.canvas.generation import definitions as generation_commands
from opendirector_backend.modules.canvas.content import NodeContent
from opendirector_backend.modules.canvas.asset_nodes import AssetNodes
from opendirector_backend.infrastructure.processes import ProcessRunner
from .platform_services import platform_services
from opendirector_backend.infrastructure.audio_waveform import FFmpegWaveformExtractor
from opendirector_backend.modules.assets.waveforms import AudioWaveforms
from opendirector_backend.modules.assets.thumbnails import MediaThumbnails
from opendirector_backend.infrastructure.media_thumbnail import FFmpegThumbnailExtractor
from opendirector_backend.modules.assets.archives import AssetArchives
from opendirector_connection.paths import project_directory
from opendirector_backend.infrastructure.project_recycle_store import ProjectRecycleStore
from opendirector_backend.modules.projects.recycle import ProjectRecycleService
from opendirector_backend.infrastructure.model_settings import ModelSettingsStore
from opendirector_backend.modules.models.provider import builtin_providers,OpenAIChatAdapter
from opendirector_backend.modules.models.service import ModelService
from opendirector_backend.modules.models.chat import ChatService
from opendirector_backend.modules.models.generation import ModelGeneration
from opendirector_backend.modules.models.text_generation import text_adapters
from opendirector_backend.modules.models.image_generation import image_adapters
from opendirector_backend.modules.models.video_generation import video_adapters
from opendirector_backend.modules.models.audio_generation import audio_adapters
from opendirector_backend.modules.jobs.acceptance import GenerationAcceptance
from opendirector_backend.modules.jobs.coordinator import JobCoordinator
from opendirector_backend.modules.jobs.executors import Executors
from opendirector_backend.modules.jobs.outputs import JobOutputs
from opendirector_backend.modules.jobs.controls import JobControls
from opendirector_backend.modules.jobs.queries import JobQueries
from opendirector_backend.modules.assistant.storage import AgentStore
from opendirector_backend.modules.assistant.service import AgentService
from opendirector_backend.modules.assistant.tool_bridge import ToolBridge
from opendirector_backend.modules.assistant.tools import ToolRegistry
from opendirector_backend.modules.assistant.runtime import AgentRuntime
from opendirector_backend.modules.skills.storage import SkillStore
from opendirector_backend.modules.skills.service import SkillLibrary
from opendirector_backend.modules.skills.builtin import builtin_skills


@dataclass(frozen=True)
class Runtime:
    paths: ApplicationPathProvider
    nodes: NodeTypeRegistry
    capabilities: CapabilityCatalog
    projects: ProjectService
    commands: CommandDispatcher
    queries: ProjectQueries
    assets: AssetPublication
    archives: AssetArchives
    waveforms: AudioWaveforms
    video_frames: object
    thumbnails: MediaThumbnails
    processes: ProcessRunner
    recycle: ProjectRecycleService
    models: ModelService
    chat: ChatService
    admissions: GenerationAcceptance
    jobs: JobCoordinator
    generation: ModelGeneration
    assistant: AgentService
    agent_tools: ToolBridge
    agent_engine: AgentRuntime
    skills: SkillLibrary
    web: object
    downloads: object
    motion_renders: object
    motion_frames: object
    motion_library: object
    platform_services: object
    project_archives: object = None

    def health(self) -> dict:
        value = {"contractVersion": 1, "application": "OpenDirector", "version": __version__,
                 "status": "ready", "platform": self.paths.platform,
                 "browserSupport": ["arkweb"] if self.paths.platform == 'harmonyos' else ["chrome", "chromium"]}
        return self.nodes.catalog.validate(RUNTIME + "HealthResponse", value)


def create_runtime(platform: str | None = None,*,generation_adapters=None,paths=None,
                   ffmpeg=None,ffprobe=None,providers=None,model_transport=None,
                   tool_names=None,node_create_kinds=None,scheduling_policy=None) -> Runtime:
    if paths is None:
        paths = desktop_paths(platform)
    services = platform_services(paths.platform)
    nodes = NodeTypeRegistry(ContractCatalog.shared_builtin(), builtin_node_definitions())
    store = SQLiteProjectStore(project_directory(paths.application_paths()), create_storage_registry(nodes), services.projects)
    projects = ProjectService(store)
    processes=services.processes
    from opendirector_backend.infrastructure.desktop_resources import media_tool, font_candidates as desktop_font_candidates
    ffmpeg = ffmpeg or media_tool('ffmpeg')
    ffprobe = ffprobe or media_tool('ffprobe')
    assets = AssetPublication(projects,nodes,services.assets,FFprobeMediaProbe(executable=ffprobe,runner=processes,catalog=nodes.catalog))
    archives=AssetArchives(assets,paths.application_paths().cache/'downloads')
    waveforms=AudioWaveforms(assets,FFmpegWaveformExtractor(processes,executable=ffmpeg),paths.application_paths().cache/'waveforms')
    thumbnails=MediaThumbnails(assets,FFmpegThumbnailExtractor(processes,executable=ffmpeg),paths.application_paths().cache/'thumbnails')
    assets.deletions.cleanup_hooks.extend([waveforms.purge,archives.purge,thumbnails.purge])
    content=NodeContent(projects,assets)
    from opendirector_backend.modules.motion.service import Motions
    motions=Motions(projects,assets,nodes,content)
    providers=providers if providers is not None else builtin_providers()
    models=ModelService(ModelSettingsStore(paths.application_paths().config/'models'/'settings.sqlite3'),providers,OpenAIChatAdapter(providers,transport=model_transport),nodes.catalog)
    # Explicit overrides remain a test/composition seam; production uses real adapters.
    jobs=JobCoordinator(projects,assets,Executors(store.registry.catalog),JobOutputs(projects,assets.files),policy=scheduling_policy)
    models.adapter.resources=jobs.resources
    processes.resources=jobs.resources
    from opendirector_backend.modules.motion.generation import MotionGeneration
    motion_generation=MotionGeneration(models,jobs)
    adapters=((*text_adapters(models),*image_adapters(models,jobs),*video_adapters(models,jobs),*audio_adapters(models,jobs))
              if generation_adapters is None else generation_adapters(models,jobs) if callable(generation_adapters) else generation_adapters)
    if generation_adapters is None:
        from opendirector_backend.modules.motion.service import generation_adapters as motion_adapters
        adapters=(*adapters,*motion_adapters(models,motion_generation))
    generation=ModelGeneration(models,store.registry.catalog,jobs,adapters)
    admissions=GenerationAcceptance(projects,assets,nodes,generation,
        accepting=lambda:jobs.accepting,notify=jobs.notify,validate_profile=jobs.validate_admission)
    generation.acceptance=admissions
    from opendirector_backend.modules.media.admission import MediaEdits
    from opendirector_backend.modules.media.execution import LocalMediaExecution
    from opendirector_backend.modules.media.video_frames import VideoFrames
    video_frames=VideoFrames(assets,processes,paths.application_paths().cache/'video-frames',ffmpeg=ffmpeg,ffprobe=ffprobe)
    assets.deletions.cleanup_hooks.append(video_frames.purge)
    local_edits=MediaEdits(projects,assets,jobs,video_frames)
    local_executor=LocalMediaExecution(projects,assets,processes,ffmpeg=ffmpeg,ffprobe=ffprobe).profile()
    from opendirector_backend.modules.timeline.execution import TimelineExecution
    from opendirector_backend.modules.web.storage import WebStore
    from opendirector_backend.modules.web.service import WebResearch
    from opendirector_backend.modules.downloads.store import DownloadStore
    from opendirector_backend.modules.downloads.service import NetworkImports
    web=WebResearch(WebStore(paths.application_paths().data/'web'/'research.sqlite3'),nodes.catalog,projects)
    web.resources=jobs.resources
    downloads=NetworkImports(projects,assets,jobs,DownloadStore(paths.application_paths().data/'web'/'downloads.sqlite3'),web)
    jobs.executors=generation.executors((downloads.profile(),local_executor))
    jobs.controls=JobControls(jobs)
    from opendirector_backend.modules.timeline.service import Timelines
    timelines=Timelines(projects,assets,nodes)
    from opendirector_backend.modules.timeline.render import TimelineRenders
    from opendirector_backend.modules.motion.render import MotionRenders
    motion_renders=MotionRenders(projects,motions,assets,jobs)
    from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames,HarmonyMotionFrames
    motion_frames=(HarmonyMotionFrames(assets,paths.application_paths().data/'motion-frames') if paths.platform=='harmonyos' else DesktopMotionFrames(assets))
    from opendirector_backend.infrastructure.motion_font import MotionFont
    font_candidates=[Path(ffmpeg).parent.parent/'fonts/NotoSansCJKsc-Regular.otf'] if ffmpeg else []
    if paths.platform=='harmonyos':
        font_candidates.append(Path(__file__).resolve().parents[4]/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf')
    else:font_candidates.extend(desktop_font_candidates())
    if os.environ.get('OPENDIRECTOR_SUBTITLE_FONT'):font_candidates.insert(0,Path(os.environ['OPENDIRECTOR_SUBTITLE_FONT']))
    motion_frames.font=MotionFont(next((p for p in font_candidates if p.is_file()),font_candidates[0]))
    motion_renders.font=motion_frames.font
    motion_generation.frames=motion_frames
    motion_generation.credentials=generation.credentials
    from opendirector_backend.modules.motion.generation_inputs import MotionGenerationInputs
    renders=TimelineRenders(projects,assets,jobs,motion_frames)
    from opendirector_backend.modules.motion.execution import MotionExecution
    from opendirector_backend.modules.motion.publication import MotionJobResults
    motion_executor=MotionExecution(projects,assets,motion_frames,processes,ffmpeg=ffmpeg,ffprobe=ffprobe).profile()
    jobs.executors=jobs.executors.extended(motion_executor,TimelineExecution(projects,assets,processes,video_frames,motion_frames=motion_frames,ffmpeg=ffmpeg,ffprobe=ffprobe).profile())
    jobs.output_consumer=MotionJobResults(projects,assets,jobs.outputs,resolve_model=admissions.admissions.resolve,types=nodes,timeline_basis=renders.basis)
    jobs.output_consumer.motion_generation=motion_generation
    from opendirector_backend.modules.motion.recovery import MotionRecovery
    motion_recovery=MotionRecovery(admissions,motion_generation,jobs)
    from opendirector_backend.modules.motion.inspection import MotionInspections
    motion_inspections=MotionInspections(projects,motions,assets,motion_frames,jobs)
    jobs.executors=jobs.executors.extended(motion_inspections.profile())
    from opendirector_backend.modules.canvas.history import definitions as history_commands
    from opendirector_backend.modules.motion_library.service import MotionLibrary
    from opendirector_backend.modules.motion_library.storage import MotionLibraryStore
    from opendirector_backend.modules.motion_library.instantiation import MotionLibraryInstances
    motion_library=MotionLibrary(MotionLibraryStore(paths.application_paths().data/'motion-library'/'library.sqlite3'),nodes.catalog,motions=motions)
    motion_library.decorate=motion_renders.decorate
    motion_instances=MotionLibraryInstances(motion_library,motions,generation)
    from opendirector_backend.modules.motion_library.bindings import MotionLibraryBindings
    motion_bindings=MotionLibraryBindings(motion_library,motions,generation)
    admissions.freeze_basis=MotionGenerationInputs(motion_frames.font,generation.configuration,motion_bindings).freeze
    jobs.output_consumer.freeze_basis=admissions.freeze_basis
    commands = CommandDispatcher(projects, [*motion_instances.definitions(),*history_commands(projects,assets),*motions.definitions(),*motion_renders.definitions(),*timelines.definitions(),*renders.definitions(),*project_commands(),*asset_commands(assets),*canvas_commands(nodes,timelines,generation,motions),
                                          *reference_commands(nodes,generation),*generation_commands(generation,motion_bindings),*content.definitions(),
                                          *AssetNodes(projects,assets,nodes,jobs=jobs).definitions(),*assets.deletions.definitions(),
                                          *downloads.definitions(),*admissions.definitions(),*motion_recovery.definitions(),*motion_inspections.definitions(),*local_edits.definitions(),*jobs.controls.definitions()])
    downloads.commands=commands
    jobs.inspections=motion_inspections
    jobs.motion_renders=motion_renders
    from opendirector_backend.modules.jobs.plans import TaskPlans
    plans=TaskPlans(projects,jobs,commands)
    commands.definitions.update({d.name:d for d in plans.definitions()})
    jobs.plans=plans;jobs.executors=jobs.executors.extended(plans.profile())
    from opendirector_backend.modules.jobs.admission import QueueAdmission
    commands.admission=QueueAdmission(jobs)
    recycle=ProjectRecycleService(projects,ProjectRecycleStore(store))
    commands.lifecycle=recycle
    recycle.dispatcher=commands
    editors=builtin_document_editors()
    queries=ProjectQueries(projects,commands,content=content,types=nodes,assets=assets,editors=editors,jobs=JobQueries(jobs),generation=generation,video_frames=video_frames,motion_renders=motion_renders,motion_recovery=motion_recovery,motion_inspections=motion_inspections,timeline_renders=renders)
    assistant=AgentService(AgentStore(paths.application_paths().data/'assistant'/'runs.sqlite3',nodes.catalog),projects)
    registry=ToolRegistry(nodes.catalog,tool_names=tool_names,node_create_kinds=node_create_kinds)
    agent_tools=ToolBridge(assistant,queries,commands,assets,nodes,web=web,downloads=downloads,registry=registry,library=motion_library)
    skills=SkillLibrary(SkillStore(paths.application_paths().data/'skills'/'library.sqlite3'),nodes.catalog,builtins=builtin_skills())
    from opendirector_backend.modules.project_archives.service import ProjectArchives
    project_archives=ProjectArchives(projects,assets,motion_library,assistant,jobs,paths.application_paths().cache/'project-archives',ledger=paths.application_paths().data/'project-archives',font=motion_frames.font,version=__version__)
    recycle.activity_guards.append(project_archives.project_reasons)
    motion_library.project_resolver=project_archives.library_dependency
    return Runtime(project_archives=project_archives,paths=paths, nodes=nodes, capabilities=CapabilityCatalog(nodes, commands.available_commands(),editors=editors),
                   projects=projects, commands=commands,queries=queries,assets=assets,archives=archives,waveforms=waveforms,video_frames=video_frames,thumbnails=thumbnails,processes=processes,recycle=recycle,models=models,chat=ChatService(models,projects),admissions=admissions,jobs=jobs,generation=generation,
                   assistant=assistant,agent_tools=agent_tools,agent_engine=AgentRuntime(assistant,agent_tools,models,skills=skills),skills=skills,web=web,downloads=downloads,motion_renders=motion_renders,motion_frames=motion_frames,motion_library=motion_library,platform_services=services)
