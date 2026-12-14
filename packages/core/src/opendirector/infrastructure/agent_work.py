"""Retention for per-turn agent runtime state outside the project."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
from uuid import UUID

from opendirector.infrastructure.creation_records import durable_json
from opendirector.infrastructure.execution_files import is_reparse_or_link

KEEP_TURNS = 20


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _turn_id(value) -> UUID | None:
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        return None


def _project_id(project: Path) -> UUID | None:
    if is_reparse_or_link(project):
        return None
    file = project / 'project.json'
    if is_reparse_or_link(file):
        return None
    try:
        saved = json.loads(file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return _turn_id(saved.get('id')) if isinstance(saved, dict) else None


def _references(project: Path) -> set[UUID]:
    turns = set()
    if is_reparse_or_link(project):
        return turns
    runs = project / 'agent-runs'
    if not runs.is_dir() or is_reparse_or_link(runs):
        return turns
    for sessions in runs.iterdir():
        if not sessions.name.endswith('-sessions') or is_reparse_or_link(sessions) or not sessions.is_dir():
            continue
        for entry in sessions.iterdir():
            if is_reparse_or_link(entry) or not entry.is_dir():
                continue
            file = entry / 'session.json'
            if is_reparse_or_link(file):
                continue
            try:
                saved = json.loads(file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if not isinstance(saved, dict):
                continue
            if turn := _turn_id(saved.get('workTurnId')):
                turns.add(turn)
            directory = saved.get('directory')
            if isinstance(directory, str):
                parts = Path(directory).parts
                if len(parts) > 1 and parts[-1] == 'work' and (turn := _turn_id(parts[-2])):
                    turns.add(turn)
    return turns


def _known_turns(project: Path, scope: Path) -> dict[UUID, list[Path]]:
    entries: dict[UUID, list[Path]] = {}
    runs = project / 'agent-runs'
    if not is_reparse_or_link(project) and runs.is_dir() and not is_reparse_or_link(runs):
        for entry in runs.iterdir():
            if is_reparse_or_link(entry):
                continue
            if entry.is_dir() and (turn := _turn_id(entry.name)):
                entries.setdefault(turn, []).append(entry)
            elif entry.is_file() and entry.name.endswith('.jsonl'):
                if turn := _turn_id(entry.name.split('.', 1)[0]):
                    entries.setdefault(turn, []).append(entry)
        timing = runs / 'timing'
        if timing.is_dir() and not is_reparse_or_link(timing):
            for file in timing.iterdir():
                if is_reparse_or_link(file) or not file.is_file():
                    continue
                if turn := _turn_id(file.name.split('.', 1)[0]):
                    entries.setdefault(turn, []).append(file)
    if scope.is_dir() and not is_reparse_or_link(scope):
        for folder in scope.iterdir():
            if is_reparse_or_link(folder) or not folder.is_dir():
                continue
            if turn := _turn_id(folder.name):
                entries.setdefault(turn, []).append(folder)
    return entries


def _session_turn(file: Path, root: Path) -> UUID | None:
    try:
        with file.open('rb') as stream:
            header = json.loads(stream.readline(16384))
    except (OSError, ValueError):
        return None
    if not isinstance(header, dict):
        return None
    cwd = header.get('cwd')
    if not isinstance(cwd, str):
        return None
    work = Path(cwd)
    if not work.is_absolute():
        return None
    try:
        if work.name != 'work' or work.parent.parent.resolve() != root.resolve():
            return None
    except (OSError, RuntimeError):
        return None
    return _turn_id(work.parent.name)


def _prune_native_sessions(root: Path, retained: set[UUID]) -> int:
    if is_reparse_or_link(root) or not root.is_dir():
        return 0
    directory = root / 'pi-sessions'
    if not directory.is_dir() or is_reparse_or_link(directory):
        return 0
    native = directory / 'native'
    if not native.is_dir() or is_reparse_or_link(native):
        return 0
    freed = 0
    for file in native.iterdir():
        if is_reparse_or_link(file) or not file.is_file():
            continue
        turn = _session_turn(file, root)
        if turn is None or turn in retained:
            continue
        result = _remove(file)
        if result is not None:
            freed += result
    return freed


def _mtime(path: Path) -> float:
    try:
        return path.lstat().st_mtime
    except OSError:
        return 0.0


def _size(path: Path) -> int:
    if is_reparse_or_link(path):
        return 0
    try:
        info = path.lstat()
    except OSError:
        return 0
    if not stat.S_ISDIR(info.st_mode):
        return info.st_size
    total = 0
    for root, folders, files in os.walk(path, followlinks=False):
        folders[:] = [name for name in folders if not is_reparse_or_link(Path(root) / name)]
        for name in files:
            file = Path(root) / name
            if is_reparse_or_link(file):
                continue
            try:
                total += file.lstat().st_size
            except OSError:
                continue
    return total


def _make_writable(path: Path) -> None:
    if is_reparse_or_link(path):
        raise PermissionError(str(path))
    info = path.lstat()
    extra = stat.S_IRWXU if stat.S_ISDIR(info.st_mode) else stat.S_IWRITE
    path.chmod(stat.S_IMODE(info.st_mode) | extra)


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except PermissionError:
        _make_writable(path)
        path.unlink()


def _rmdir(path: Path) -> None:
    try:
        os.rmdir(path)
    except PermissionError:
        _make_writable(path)
        os.rmdir(path)


def _delete(path: Path) -> None:
    if is_reparse_or_link(path):
        try:
            _rmdir(path)
            return
        except OSError:
            _unlink(path)
            return
    try:
        info = path.lstat()
    except OSError:
        return
    if not stat.S_ISDIR(info.st_mode):
        _unlink(path)
        return
    _make_writable(path)
    with os.scandir(path) as entries:
        for entry in entries:
            _delete(Path(entry.path))
    _rmdir(path)


def _remove(path: Path) -> int | None:
    if is_reparse_or_link(path) or not path.exists():
        return None
    freed = _size(path)
    try:
        _delete(path)
    except OSError:
        return None
    return freed


def prune_work(project: Path, scope: Path, *, keep: int = KEEP_TURNS,
               protected: set[UUID] | None = None) -> dict:
    """Delete unreferenced turns beyond the newest `keep` in this project's scope."""
    entries = _known_turns(project, scope)
    retained = _references(project) | (protected or set())
    ordered = sorted(entries, key=lambda turn: max((_mtime(path) for path in entries[turn]), default=0.0),
                     reverse=True)
    retained.update(ordered[:keep])
    removed_turns = freed = 0
    for turn in ordered:
        if turn in retained:
            continue
        results = [_remove(path) for path in entries[turn]]
        if any(result is not None for result in results):
            removed_turns += 1
            freed += sum(result for result in results if result is not None)
    freed += _prune_native_sessions(scope, retained)
    if not is_reparse_or_link(project):
        freed += _prune_native_sessions(project / 'agent-runs', retained)
    stats = {'at': _now(), 'project': project.name, 'removedTurns': removed_turns,
             'freedBytes': freed, 'retainedTurns': len(set(entries) & retained)}
    if not is_reparse_or_link(scope):
        scope.mkdir(parents=True, exist_ok=True)
        durable_json(scope / 'prune-state.json', stats)
    return stats


def prune_all(projects: Path, runtime_root: Path, *, keep: int = KEEP_TURNS) -> dict:
    """Apply the retention policy to every project at startup."""
    projects_seen = removed_turns = freed = 0
    scopes: dict[UUID, list[Path]] = {}
    if projects.is_dir():
        for project in projects.iterdir():
            if is_reparse_or_link(project) or not project.is_dir():
                continue
            project_id = _project_id(project)
            if project_id is not None:
                scopes.setdefault(project_id, []).append(project)
    for project_id, paths in scopes.items():
        if len(paths) != 1:
            continue
        try:
            stats = prune_work(paths[0], runtime_root / str(project_id), keep=keep)
        except OSError:
            continue
        projects_seen += 1
        removed_turns += stats['removedTurns']
        freed += stats['freedBytes']
    summary = {'at': _now(), 'projects': projects_seen, 'removedTurns': removed_turns, 'freedBytes': freed}
    runtime_root.mkdir(parents=True, exist_ok=True)
    durable_json(runtime_root / 'prune-state.json', summary)
    return summary


def remove_project_work(runtime_root: Path, project_id: UUID) -> None:
    """Drop one project's runtime scope after its directory is permanently removed."""
    scope = runtime_root / str(project_id)
    if scope.is_dir() and not is_reparse_or_link(scope):
        _remove(scope)
