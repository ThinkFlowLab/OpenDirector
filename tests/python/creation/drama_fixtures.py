from io import BytesIO
from uuid import UUID, uuid4

from opendirector.application.library.creation_assets import CreationAssets
from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets
from opendirector.domain.creation.assets import AssetProvenance
from opendirector.domain.creation.drama_l1_l5 import ShotAssetStateRef
from opendirector.domain.creation.drama_script import Citation, Scene, Shot, Storyboard
from opendirector.domain.creation.drama_registry import DramaAssetSpec
from opendirector.infrastructure.creation_projects import CreationProjects
from opendirector.infrastructure.model_configs import ModelConfigs
from PIL import Image
from test_creation_canvas_service import send
from xlsx_fixture import xlsx


def png_bytes(color: str = 'navy', size: tuple[int, int] = (72, 128)) -> bytes:
    buf = BytesIO()
    Image.new('RGB', size, color).save(buf, 'PNG')
    return buf.getvalue()


def import_project_file(store: CreationProjects, pid: UUID, session: str, name: str, raw: bytes, expected_kind: str | None = None):
    inferred_kind = expected_kind or ('text' if name.lower().endswith(('.md', '.txt')) else 'file')
    if inferred_kind in {'image', 'video', 'audio'}:
        tool_assets = CreationToolAssets(store)
        rec = tool_assets.import_file(pid, uuid4(), name, raw, session, provenance=AssetProvenance(source='upload'))
        return tool_assets.assets.get(pid, rec['id'])
    handle = uuid4()
    assets = CreationAssets(store)
    writer = assets.uploads.begin(pid, handle, session, name, expected_kind=inferred_kind)
    writer.write(raw)
    writer.finish()
    receipt = send(store, pid, 'asset.import', session=session, uploadHandle=handle, name=name, expectedKind=inferred_kind)
    assert receipt.status == 'applied', receipt
    return store.snapshot(pid).assets[-1]


def local_model(configs, kind, model, url, protocol='openai', **options):
    return configs.save(kind, url, model, '', connection_type='self_hosted', protocol=protocol,
                        auth_mode='none', capability_auto_check=False, **options)


def make_asset(key, kind, name, **fields):
    return DramaAssetSpec(key=key, kind=kind, name=name, **fields)


def state_ref(key, **fields):
    return ShotAssetStateRef(assetKey=key, **fields)


def make_shot(number, duration_ms, text, source_id, locator, *, speech=None, **fields):
    if speech is not None:
        fields.update(dialogue=speech.line, dialogueSpec=speech)
    return Shot(number=number, durationMs=duration_ms, text=text,
                sources=(Citation(assetId=source_id, locator=locator),), **fields)


def one_scene(title, scene_title, *, shots, scene_id=None, **fields):
    scene = Scene(title=scene_title, shots=shots, sceneId=scene_id)
    return Storyboard(title=title, scenes=(scene,), **fields)


def llm_asset(key, kind, name, **fields):
    return dict(key=key, kind=kind, name=name, **fields)


def llm_segment(segment_id, scene_id, title, **fields):
    return dict(id=segment_id, sceneId=scene_id, sceneTitle=title, **fields)


def llm_shot(number, segment_id, duration_ms, sources, **fields):
    return dict(number=number, segmentId=segment_id, durationMs=duration_ms, segmentIds=sources, **fields)


def sheet_bytes(*rows):
    from xml.sax.saxutils import escape

    sheet = []
    for i, row in enumerate(rows, 1):
        cells = ''.join(
            f'<c r="{col}{i}" t="inlineStr"><is><t>{escape(text)}</t></is></c>'
            for col, text in zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', row) if text is not None
        )
        sheet.append(f'<row r="{i}">{cells}</row>')
    buf = BytesIO()
    xlsx(buf, ''.join(sheet))
    return buf.getvalue()


def save_mock_configs(repo_path) -> tuple[ModelConfigs, dict[str, UUID]]:
    configs = ModelConfigs(repo_path)
    capabilities = {
        'outputs': [{'resolution': '768P', 'durations': [3, 4, 5], 'width': 1344, 'height': 768}],
        'defaultResolution': '768P', 'defaultDuration': 4, 'dimensionStep': 32,
    }
    ids = {}
    for kind, model in [('image', 'MiniMax-H3-Image'), ('video', 'test-video-model'), ('audio', 'test-audio-model')]:
        options = {'video_capabilities': capabilities} if kind == 'video' else {}
        saved = local_model(configs, kind, model, 'http://127.0.0.1:12345/v1', protocol=None, **options)
        ids[kind] = UUID(saved['id'])
    return configs, ids
