"""Translate valid legacy test artwork to the current model wire protocol."""
from opendirector_backend.modules.motion.author_document import project_author,compile_author


def author(bundle):return project_author(bundle)


def canonical(bundle):
    scene=bundle['scene'];output={k:scene[k] for k in ['width','height','duration','ticksPerSecond','frameRate']}
    return compile_author(author(bundle),output,list(bundle['resources'].values()))['bundle']
