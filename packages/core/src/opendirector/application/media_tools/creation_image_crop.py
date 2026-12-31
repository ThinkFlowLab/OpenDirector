"""Render and apply a crop using the same project transaction as the canvas editor."""
from uuid import uuid4, uuid5

from filelock import FileLock, Timeout
from PIL import Image

from opendirector.domain.creation.assets import Asset, AssetProvenance
from opendirector.domain.creation.canvas import media_card_size
from opendirector.domain.creation.commands import parse_command
from opendirector.domain.creation.editors import ImageCropData, ImageCropDocument
from opendirector.domain.creation.project import ProjectSnapshot
from opendirector.domain.creation.validation import ContractError, validate_command
from opendirector.domain.projects import ProjectError
from opendirector.media.processing import Workspace, open_image
from opendirector.ports.files import AssetFileWrite
from opendirector.ports.gateway import gateway
from ..creation.creation_canvas import CreationCanvas, asset_ref, current_asset


def crop_pixels(image, options):
    """Match the editor's rotated, then mirrored coordinate space and CSS filters."""
    rotations = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                 270: Image.Transpose.ROTATE_90}
    if options.rotation:
        image = image.transpose(rotations[options.rotation])
    if options.flipX:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    if options.flipY:
        image = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    w, h = image.size
    if options.aspect == 'free':
        cw, ch = max(1, w * options.freeWidth / 100), max(1, h * options.freeHeight / 100)
    else:
        rw, rh = (w, h) if options.aspect == 'original' else map(int, options.aspect.split(':'))
        ratio = rw / rh
        cw = min(w, h * ratio) / (options.zoom / 100)
        ch = cw / ratio
    x, y = (w - cw) * options.x / 100, (h - ch) * options.y / 100
    size = options.output_size(w, h) if not options.rotation % 180 else options.output_size(h, w)
    if all(float(v).is_integer() for v in (x, y, cw, ch)) and size == (int(cw), int(ch)):
        image = image.crop((int(x), int(y), int(x + cw), int(y + ch)))
    else:
        image = image.transform(size, Image.Transform.EXTENT, (x, y, x + cw, y + ch),
                                resample=Image.Resampling.BICUBIC)
    alpha = image.getchannel('A')
    rgb = image.convert('RGB')
    if options.brightness != 100:
        rgb = rgb.point([max(0, min(255, round(v * options.brightness / 100))) for v in range(256)] * 3)
    if options.contrast != 100:
        factor = options.contrast / 100
        rgb = rgb.point([max(0, min(255, round((v - 127.5) * factor + 127.5))) for v in range(256)] * 3)
    if options.saturation != 100:
        s = options.saturation / 100
        r, g, b = .213, .715, .072
        rgb = rgb.convert('RGB', (
            r+(1-r)*s, g*(1-s), b*(1-s), 0,
            r*(1-s), g+(1-g)*s, b*(1-s), 0,
            r*(1-s), g*(1-s), b+(1-b)*s, 0))
    rgb.putalpha(alpha)
    return rgb


class CreationImageCrop:
    def __init__(self, projects):
        self.projects = projects
        self.canvas = CreationCanvas(projects)
        self.assets = self.canvas.assets

    def execute(self, command, *, session=None, source='ui'):
        lock = gateway().child(self.projects.state_dir, f'image-crop-{command.projectId}-{command.commandId}.lock')
        try:
            with FileLock(lock, timeout=0):
                replay = self.projects.replay(command)
                return replay if replay is not None else self._execute(command, session, source)
        except Timeout as error:
            raise ProjectError('此图片裁剪正在进行，请等待结果。', 409) from error

    def _execute(self, command, session, source):
        pid, req = command.projectId, command.payload
        if source in {'ui', 'agent'}:
            self.projects.verify_session(pid, session)
        snapshot = self.projects.snapshot(pid)
        try:
            validate_command(command, snapshot)
            self.canvas._editable(snapshot.model_dump(mode='json'), req.sourceItemId)
            item = next(i for i in snapshot.canvasItems if i.id == req.sourceItemId)
            if item.kind != 'image':
                raise ContractError('invalid_input', '图片裁剪需要图片来源节点。', item.id)
            actual = current_asset(snapshot, item)
            if actual is None or asset_ref(actual) != req.source:
                raise ContractError('revision_conflict', '图片来源已变化，请重新打开编辑器。', item.id)
            old = None
            if req.reuseCrop:
                ref = next((r for r in item.editors if r.kind == 'image_crop'), None)
                old = next((d for d in snapshot.editorDocuments if ref and d.id == ref.id), None)
                if old is None or old.kind != 'image_crop':
                    raise ContractError('reference_invalid', '未找到可继续编辑的裁剪文档。', item.id)
                versions = {(v.objectType, v.id): v.revision for v in command.expectedVersions}
                if versions.get(('editor_document', old.id)) != old.revision:
                    raise ContractError('version_required' if ('editor_document', old.id) not in versions else 'revision_conflict', '请提供当前裁剪文档版本。', old.id)
            crop_ref = old.data.source if old else req.source
            original = self.assets._reference(snapshot, crop_ref)
        except ContractError as error:
            def reject(_):
                raise error
            return self.projects.commit(command, reject, session=session, source=source)

        handle = uuid4()
        name = gateway().asset_name(f'{actual.name.rsplit(".", 1)[0]}-crop.png')
        with Workspace() as workspace:
            raw, output = workspace.path / 'source', workspace.path / 'crop.png'
            self.assets.copy_input(snapshot, original, raw, for_publication=True)
            with raw.open("rb") as stream:
                image = open_image(stream)
            result = crop_pixels(image, req.options)
            result.save(output, 'PNG')
            upload = self.assets.stage_output(pid, handle, name, output, expected_kind='image')
        aid = gateway().upload_asset_id(pid, handle)
        staged = Asset(id=aid, projectId=pid, kind='image', name=name, path=f'assets/{aid}',
            metadata=upload.metadata, fingerprint=upload.fingerprint, provenance=AssetProvenance(source='upload'))
        write = AssetFileWrite(assetId=aid, uploadHandle=handle, fingerprint=staged.fingerprint, size=staged.metadata.size)
        doc = ImageCropDocument(id=old.id if old else uuid5(command.commandId, 'editor'),
            revision=old.revision if old else 1, projectId=pid, kind='image_crop',
            data=ImageCropData(source=crop_ref, options=req.options, width=result.width, height=result.height))

        def apply(before):
            augmented = before.model_copy(update={'assets': (*before.assets, staged)})
            ops = [dict(type='editor.save' if old else 'editor.create', payload=dict(document=doc.model_dump(mode='json')))]
            if not old:
                ops.append(dict(type='canvas.attachEditor', payload=dict(itemId=item.id, editorId=doc.id)))
            ops.append(dict(type='canvas.applyEdit', payload=dict(itemId=item.id, source=req.source.model_dump(mode='json'),
                asset=asset_ref(staged).model_dump(mode='json'), editorId=doc.id)))
            width, height = media_card_size(item.kind, doc.data.width, doc.data.height, item.width, item.height)
            if (width, height) != (item.width, item.height):
                ops.append(dict(type='canvas.update', payload=dict(itemId=item.id, width=width, height=height)))
            batch = parse_command(dict(commandId=command.commandId, projectId=pid, type='creation.batch',
                expectedVersions=[v.model_dump(mode='json') for v in command.expectedVersions], payload=dict(operations=ops)))
            result = self.canvas.apply(augmented, batch, source=source, staged={aid})
            return result.model_copy(update={'assets': tuple(
                asset.model_copy(update={'revision': 1}) if asset.id == aid else asset
                for asset in result.assets)})

        receipt = self.projects.commit(command, apply, session=session, source=source, files=(write,))
        if receipt.status in {'rejected', 'noop'}:
            self.projects.discard_uncommitted_files(pid, (write,))
        return receipt
