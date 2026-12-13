"""Create ignored test evidence directories without requiring historic reports."""
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]


def artifact_directory(name):
    relative=Path(name)
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Test evidence must stay under the local artifact directory')
    target=ROOT/'.local'/relative
    target.mkdir(parents=True,exist_ok=True)
    return target
