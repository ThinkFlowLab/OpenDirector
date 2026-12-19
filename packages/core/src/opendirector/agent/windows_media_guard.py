from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


TOOLS = ('ffmpeg', 'ffprobe')
DEFAULT_PATHEXT = '.COM;.EXE;.BAT;.CMD'
NATIVE_EXTENSIONS = frozenset(('.com', '.exe'))
INITIALIZATION_FAILURES = frozenset((
    0xC0000142,
    0xC0000135,
    0xC000007B,
    0xC0000139,
    0xC0000138,
    0xC000012F,
))
STATE_ENV = 'OPENDIRECTOR_MEDIA_TOOL_STATE'
SHIM_DIR_ENV = 'OPENDIRECTOR_MEDIA_TOOL_SHIM'
PROBE_TIMEOUT = 5
PROBE_TIMEOUT_EXIT = 124


def status_code(code):
    return int(code) & 0xFFFFFFFF


def exit_status(code):
    value = status_code(code)
    return value - 0x100000000 if value >= 0x80000000 else value


def initialization_failure(code):
    return status_code(code) in INITIALIZATION_FAILURES


def failure_message(tool, code, blocked=False):
    status = status_code(code)
    if blocked:
        return (f'{tool} was not launched again because it failed to initialize earlier in this turn '
                f'(exit status 0x{status:08X} / {status}). Further {tool} launches are blocked for this turn; '
                'start a new turn to retry.')
    return (f'{tool} failed to initialize (exit status 0x{status:08X} / {status}). '
            f'Further {tool} launches are blocked for this turn; start a new turn to retry.')


def marker_path(state_dir, tool):
    return Path(state_dir) / f'{tool}.failed'


def healthy_path(state_dir, tool):
    return Path(state_dir) / f'{tool}.healthy'


def blocked_status(state_dir, tool):
    if not state_dir:
        return None
    path = marker_path(state_dir, tool)
    try:
        return int(path.read_text(encoding='utf-8').strip(), 16)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return 0xC0000142


def healthy_marker(state_dir, tool):
    return bool(state_dir) and healthy_path(state_dir, tool).is_file()


def record_failure(state_dir, tool, code):
    if not state_dir:
        return
    try:
        path = marker_path(state_dir, tool)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{status_code(code):08X}', encoding='utf-8')
        healthy_path(state_dir, tool).unlink(missing_ok=True)
    except OSError:
        pass


def record_healthy(state_dir, tool):
    if not state_dir:
        return
    try:
        path = healthy_path(state_dir, tool)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('1', encoding='utf-8')
    except OSError:
        pass


def _path_key(value):
    return os.path.normcase(os.path.abspath(str(value)))


_LOCKS_GUARD = threading.Lock()
_LOCKS = {}


@contextmanager
def _tool_lock(state_dir, tool):
    if not state_dir:
        yield
        return
    lock_path = Path(state_dir) / f'{tool}.lock'
    key = _path_key(lock_path)
    with _LOCKS_GUARD:
        entry = _LOCKS.get(key)
        if entry is None:
            entry = [threading.Lock(), 0]
            _LOCKS[key] = entry
        entry[1] += 1
        thread_lock = entry[0]
    try:
        with thread_lock:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            with open(lock_path, 'a+b') as handle:
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b'\0')
                    handle.flush()
                if os.name == 'nt':
                    import msvcrt
                    while True:
                        handle.seek(0)
                        try:
                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                            break
                        except OSError as error:
                            if error.errno not in (11, 13, 35, 36) and getattr(error, 'winerror', None) != 33:
                                raise
                            time.sleep(0.05)
                    try:
                        yield
                    finally:
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        with _LOCKS_GUARD:
            entry = _LOCKS.get(key)
            if entry is not None:
                entry[1] -= 1
                if entry[1] == 0:
                    del _LOCKS[key]


def _pathextensions(pathext):
    if pathext is None:
        pathext = DEFAULT_PATHEXT
    extensions = tuple(dict.fromkeys(
        ext.strip().lower() for ext in pathext.split(';')
        if ext.strip().lower() in NATIVE_EXTENSIONS))
    return extensions or ('.com', '.exe')


def find_executable(tool, path, shim_dir=None, pathext=None):
    shim = _path_key(shim_dir) if shim_dir else None
    extensions = _pathextensions(pathext)
    for entry in path.split(os.pathsep):
        if len(entry) >= 2 and entry[0] == entry[-1] == '"':
            entry = entry[1:-1]
        if not entry:
            continue
        directory = Path(entry)
        if shim is not None and _path_key(directory) == shim:
            continue
        if directory.name.lower() == '.opendirector-bin':
            continue
        for extension in extensions:
            candidate = directory / f'{tool}{extension}'
            if candidate.is_file():
                return candidate
    return None


def _probe(executable, env):
    result = subprocess.run(
        [str(executable), '-version'], env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=PROBE_TIMEOUT, check=False)
    return result.returncode


def _launch(tool, arguments, env, state_dir, shim_dir, runner, record_success, executable=None):
    if executable is None:
        executable = find_executable(tool, env.get('PATH', ''), shim_dir, env.get('PATHEXT'))
    if executable is None:
        print(f'{tool} (.exe or .com) was not found on PATH.', file=sys.stderr, flush=True)
        return 9009
    try:
        code = runner([str(executable), *arguments], env=env)
    except OSError as error:
        code = getattr(error, 'winerror', None) or error.errno or 1
        record_failure(state_dir, tool, code)
        print(f'{tool} failed to start: {error}', file=sys.stderr, flush=True)
        return status_code(code)
    if initialization_failure(code):
        record_failure(state_dir, tool, code)
        print(failure_message(tool, code), file=sys.stderr, flush=True)
    elif record_success:
        record_healthy(state_dir, tool)
    return code


def run_tool(tool, arguments, env=None, state_dir=None, shim_dir=None, runner=subprocess.call,
             probe=None):
    if tool not in TOOLS:
        raise ValueError(f'Unsupported media tool: {tool}')
    env = os.environ if env is None else env
    state_dir = env.get(STATE_ENV) if state_dir is None else state_dir
    shim_dir = env.get(SHIM_DIR_ENV) if shim_dir is None else shim_dir
    failed = blocked_status(state_dir, tool)
    if failed is not None:
        print(failure_message(tool, failed, blocked=True), file=sys.stderr, flush=True)
        return failed
    if healthy_marker(state_dir, tool):
        return _launch(tool, arguments, env, state_dir, shim_dir, runner, record_success=False)
    resolved = None
    with _tool_lock(state_dir, tool):
        failed = blocked_status(state_dir, tool)
        if failed is not None:
            print(failure_message(tool, failed, blocked=True), file=sys.stderr, flush=True)
            return failed
        if not healthy_marker(state_dir, tool):
            resolved = find_executable(tool, env.get('PATH', ''), shim_dir, env.get('PATHEXT'))
            if resolved is None:
                print(f'{tool} (.exe or .com) was not found on PATH.', file=sys.stderr, flush=True)
                return 9009
            probe_runner = _probe if probe is None else probe
            try:
                probe_code = probe_runner(resolved, env)
            except subprocess.TimeoutExpired as error:
                timeout = getattr(error, 'timeout', None) or PROBE_TIMEOUT
                print(
                    f'{tool} initialization check timed out after {timeout:g}s; '
                    'retry the command or start a new turn.',
                    file=sys.stderr, flush=True)
                return PROBE_TIMEOUT_EXIT
            except OSError as error:
                code = getattr(error, 'winerror', None) or error.errno or 1
                record_failure(state_dir, tool, code)
                print(f'{tool} failed to start: {error}', file=sys.stderr, flush=True)
                return status_code(code)
            if initialization_failure(probe_code):
                record_failure(state_dir, tool, probe_code)
                print(failure_message(tool, probe_code), file=sys.stderr, flush=True)
                return probe_code
            record_healthy(state_dir, tool)
    return _launch(
        tool, arguments, env, state_dir, shim_dir, runner,
        record_success=False, executable=resolved)


def make_launcher(directory, tool):
    from distlib.scripts import ScriptMaker

    maker = ScriptMaker(str(Path(__file__).parent), str(directory))
    maker.force = True
    maker.clobber = True
    maker.variants = {''}
    path, = maker.make(
        f'{tool}=opendirector.agent.windows_media_guard:main_{tool}',
        {'interpreter_args': ['-B', '-X', 'utf8']},
    )
    return Path(path)


def _entry(tool):
    return exit_status(run_tool(tool, sys.argv[1:]))


def main_ffmpeg():
    return _entry('ffmpeg')


def main_ffprobe():
    return _entry('ffprobe')


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    if len(argv) < 2 or argv[1] not in TOOLS:
        print(f'usage: {Path(argv[0]).name} <ffmpeg|ffprobe> [args...]', file=sys.stderr, flush=True)
        return 2
    return exit_status(run_tool(argv[1], argv[2:]))


if __name__ == '__main__':
    sys.exit(main())
