"""Installation resources are read-only; workspace data is stored separately."""
import errno
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

PACKAGE = Path(__file__).resolve().parent
BUNDLED = PACKAGE / '_bundled'
SOURCE = PACKAGE.parents[3]
SOURCE_ROOT = SOURCE if (SOURCE / 'package.json').is_file() else None
H3_OFFICIAL_PROMPT_SKILL = 'h3-official-prompt-optimization'
H3_IMAGE_PROMPT_SKILL = 'h3-image-prompt-writing'


class DataRootError(RuntimeError):
    """The configured data root cannot safely hold project data."""


def _write_probe(root: Path) -> None:
    """Prove the data volume accepts bytes and fsync before starting the API."""
    probe = root / f'.opendirector-preflight-{os.getpid()}-{uuid4().hex}.tmp'
    try:
        descriptor = os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(descriptor, b'open-director\n')
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as error:
        code = error.errno
        if code in {errno.ENOSPC, getattr(errno, 'EDQUOT', errno.ENOSPC)}:
            raise DataRootError(
                f'Data volume is full: free disk space and retry. / 数据卷空间已满：请清理磁盘空间后重试。（{root}）'
            ) from None
        if code == errno.EROFS:
            raise DataRootError(
                f'Data volume is read-only: mount it read-write and retry. / 数据卷为只读：请以可写方式挂载后重试。（{root}）'
            ) from None
        if code in {errno.EACCES, errno.EPERM}:
            raise DataRootError(
                f'Data directory is not writable (check permissions; container UID is 10001). / '
                f'数据目录不可写：请检查权限，容器内运行用户为 UID 10001。（{root}）'
            ) from None
        raise DataRootError(
            f'Data directory cannot be written: {error}. / 数据目录无法写入：{error}。'
        ) from None
    finally:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass


def _is_mountpoint(path: Path) -> bool:
    """Recognize Docker volumes and bind mounts, including same-device bind mounts."""
    if os.path.ismount(path):
        return True
    try:
        lines = Path('/proc/self/mountinfo').read_text(encoding='utf-8').splitlines()
    except OSError:
        return False
    target = os.path.realpath(path)
    for line in lines:
        fields = line.split(' ')
        if len(fields) < 5:
            continue
        mounted = re.sub(r'\\([0-7]{3})', lambda match: chr(int(match.group(1), 8)), fields[4])
        if os.path.realpath(mounted) == target:
            return True
    return False


def prepare_data_root(root: Path, *, container: bool = False) -> Path:
    """Validate the data root before anything spawns; ordinary installs may create it."""
    root = Path(root)
    if container:
        explicit = os.environ.get('OPENDIRECTOR_ROOT')
        if explicit and Path(explicit).expanduser().is_symlink():
            raise DataRootError(
                f'OPENDIRECTOR_ROOT must be a real mounted directory, not a symbolic link: {root}. / '
                f'OPENDIRECTOR_ROOT 必须是真实挂载目录，不能是符号链接：{root}。'
            )
        if not root.exists():
            raise DataRootError(
                f'Data volume is not mounted at {root}: create or mount the OpenDirector data volume before starting. / '
                f'数据卷未挂载到 {root}：请先创建或挂载 OpenDirector 数据卷再启动。'
            )
        if not root.is_dir():
            raise DataRootError(
                f'OPENDIRECTOR_ROOT is not a directory: {root}. / OPENDIRECTOR_ROOT 不是目录：{root}。'
            )
        if not _is_mountpoint(root):
            raise DataRootError(
                f'OPENDIRECTOR_ROOT is not a mounted data volume: {root}. Refusing to start with an empty project library. / '
                f'OPENDIRECTOR_ROOT 不是已挂载的数据卷：{root}。拒绝以空工程库启动。'
            )
        _write_probe(root)
        return root
    if root.exists() and not root.is_dir():
        raise DataRootError(
            f'Data root is not a directory: {root}. / 数据根目录不是文件夹：{root}。'
        )
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        if error.errno in {errno.ENOSPC, getattr(errno, 'EDQUOT', errno.ENOSPC)}:
            raise DataRootError(
                f'Disk is full while creating the data root: {root}. / 创建数据目录时磁盘空间已满：{root}。'
            ) from None
        if error.errno == errno.EROFS:
            raise DataRootError(
                f'Data root is on a read-only filesystem: {root}. / 数据目录位于只读文件系统：{root}。'
            ) from None
        if error.errno in {errno.EACCES, errno.EPERM}:
            raise DataRootError(
                f'Data root is not writable: {root}. / 数据目录不可写：{root}。'
            ) from None
        raise DataRootError(
            f'Could not create the data root {root}: {error}. / 无法创建数据目录 {root}：{error}。'
        ) from None
    _write_probe(root)
    return root


def default_data_root() -> Path:
    return (Path.home() / '.opendirector').resolve()


def data_root() -> Path:
    explicit = os.environ.get('OPENDIRECTOR_ROOT')
    if explicit:
        return Path(explicit).expanduser().resolve()
    isolated = os.environ.get('OPENDIRECTOR_DESKTOP_DATA')
    if isolated:
        return Path(isolated).expanduser().resolve() / 'workspace'
    return default_data_root()


def legacy_workspace() -> Path | None:
    if os.environ.get('OPENDIRECTOR_ROOT') or os.environ.get('OPENDIRECTOR_DESKTOP_DATA'):
        return None
    if sys.platform == 'darwin':
        parent = Path.home() / 'Library' / 'Application Support'
    elif sys.platform == 'win32':
        appdata = os.environ.get('APPDATA')
        if not appdata:
            return None
        parent = Path(appdata)
    else:
        parent = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return parent.resolve() / 'OpenDirector' / 'workspace'


def legacy_state_file(repository: Path, filename: str) -> Path | None:
    if repository.resolve() != default_data_root() or (source := legacy_workspace()) is None:
        return None
    path = source / '.opendirector' / filename
    return path if not path.is_symlink() and path.parent.resolve() == path.parent and path.is_file() else None


def web_root() -> Path:
    return SOURCE_ROOT / 'dist' if SOURCE_ROOT else BUNDLED / 'web'


def builtin_skills() -> Path:
    return SOURCE_ROOT / 'packages/agent/skills' if SOURCE_ROOT else BUNDLED / 'skills'


def h3_image_prompt_guidance(*, editing: bool) -> str:
    skill = builtin_skills() / H3_IMAGE_PROMPT_SKILL
    guide = 'image-editing.md' if editing else 'text-to-image.md'
    return '\n\n'.join(file.read_text(encoding='utf-8') for file in (
        skill / 'SKILL.md', skill / 'references' / guide,
    ))


def default_timeline_font() -> Path:
    return (SOURCE_ROOT / 'apps/web/public/fonts' if SOURCE_ROOT else web_root() / 'fonts') / 'NotoSansCJKsc-Regular.otf'
