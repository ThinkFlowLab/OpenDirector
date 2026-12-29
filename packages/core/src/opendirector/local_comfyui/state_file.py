"""Read and atomically write the local model state.json file."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def load_state_for_write(path: Path) -> tuple[dict, bool, str | None]:
    """Return stored state, whether rewriting it is safe, and a problem label."""
    try:
        raw = path.read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return {}, True, None
    except OSError as error:
        return {}, False, f'unreadable ({type(error).__name__})'
    except ValueError:
        return {}, False, 'invalid text encoding'
    try:
        value = json.loads(raw)
    except ValueError:
        return {}, False, 'invalid JSON'
    if not isinstance(value, dict):
        return {}, False, 'not a JSON object'
    enabled = value.get('enabledCapabilities')
    if enabled is not None and not (isinstance(enabled, list)
                                    and all(isinstance(item, str) for item in enabled)):
        return {}, False, 'invalid enabledCapabilities'
    return value, True, None


def write_state_atomic(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix=f'.{path.name}.', suffix='.tmp', delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(state, handle, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
