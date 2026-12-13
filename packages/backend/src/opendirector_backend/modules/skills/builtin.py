"""Packaged readonly source. Empty until complete creative skills are approved."""
from pathlib import Path
from opendirector_contracts.catalog import loads
from opendirector_backend.modules.assistant.rules import require


def builtin_skills():
    entries=loads(Path(__file__).with_name('builtin_skills.json').read_bytes())
    require(isinstance(entries,list),'SKILL_BUILTIN_INVALID','内置技能清单必须为列表。')
    for entry in entries:
        require(isinstance(entry,dict) and set(entry)=={'skillId','version','document','updatedAt'},
                'SKILL_BUILTIN_INVALID','内置技能清单条目无效。')
    return entries
