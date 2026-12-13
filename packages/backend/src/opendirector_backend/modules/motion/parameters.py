"""Shared motion generation geometry, independent of provider and renderer host."""
KEY = 'motion.parameters.v1'
REF = 'urn:opendirector:contracts:v1:motion#/$defs/Parameters'
SIZES = {'16:9': (1280, 720), '9:16': (720, 1280), '1:1': (960, 960)}
RESOLUTIONS = {'720p': SIZES,
    '1080p': {'16:9': (1920,1080), '9:16': (1080,1920), '1:1': (1440,1440)},
    '2K': {'16:9': (2560,1440), '9:16': (1440,2560), '1:1': (1920,1920)}}
DEFAULTS = {'ratio': '16:9', 'duration': 8, 'resolution': '720p', 'visualStyle': 'none'}


def describe(config, parameters, input_kinds, schema):
    from copy import deepcopy
    from .styles import choices
    schema['properties']['visualStyle']['oneOf'] = choices()
    return schema, deepcopy(DEFAULTS)


def dimensions(parameters=None):
    p=parameters or {};ratio=p.get('ratio','16:9');resolution=p.get('resolution','720p')
    sizes=RESOLUTIONS.get(resolution,RESOLUTIONS['720p']) if isinstance(resolution,str) else RESOLUTIONS['720p']
    return sizes.get(ratio,SIZES['16:9']) if isinstance(ratio,str) else SIZES['16:9']


def estimate(parameters=None):
    width,height=dimensions(parameters)
    return {'width': width, 'height': height, 'basis': 'estimated'}


def rules():
    return {'parameterKeys': ['ratio','resolution'], 'presets': [
        {'selection': [ratio,resolution], **estimate({'ratio':ratio,'resolution':resolution})} for ratio in SIZES for resolution in RESOLUTIONS]}
