"""Versioned input-v1 semantic projection, independent of record IDs and layout."""
from hashlib import sha256

import rfc8785


def input_semantic(value):
    return {'sourceNodeId':value['sourceTrace']['nodeId'], **({'sourceLibrary':value['sourceTrace']['library']} if 'library' in value['sourceTrace'] else {}), 'role':value['role'],
            'order':value['order'], 'subjectSlot':value['subjectSlot'], 'asset':value['asset']}


def snapshot_fingerprint(snapshot):
    config = snapshot['configuration']
    if config['type'] == 'generation':
        spec = config['spec']
        parts = [part if part['type'] == 'text' else {'type':'motion_library','libraryId':part['libraryId'],'version':part['version'],
            'inputs':[input_semantic(row) for row in snapshot['resolvedInputs'] if row['role']=='reference' and
                      row['sourceTrace'].get('library',{}).get('libraryId')==part['libraryId'] and
                      row['sourceTrace'].get('library',{}).get('version')==part['version']]} if part['type']=='motion_library' else {
            'type':'reference', 'inputs':[input_semantic(row) for row in snapshot['resolvedInputs']
                                         if row['referenceId'] == part['referenceId']]}
            for part in spec['promptParts']]
        configuration = {'type':'generation', 'kind':spec['kind'], 'promptParts':parts,
                         'parameters':spec['parameters'], 'parameterSchemaKey':spec['parameterSchemaKey'],
                         'model':config['model']}
        if 'motionGeneration' in config:
            configuration['motionGeneration'] = config['motionGeneration']
    elif config['type']=='media_edit' and 'operation' in config:
        configuration={key:config[key] for key in ['type','operation','sourceResultVersionId','sourceRole','processorVersion']}
    elif config['type']=='motion_inspect':
        configuration=config
    elif config['type']=='motion_render':
        configuration={key:config[key] for key in ['type','sourceResultVersionId','rendererVersion','background']}
        if 'output' in config:configuration['output']=config['output']
        if 'fontFingerprint' in config:configuration['fontFingerprint']=config['fontFingerprint']
    else:
        configuration = {'type':config['type'], 'data':config['document']['data']}
        if config['type'] == 'timeline_render':
            configuration.update(delivery=config['delivery'],subtitles=[d['data'] for d in config['subtitles']],
                                 fonts=config['fonts'], compilerVersion=config['compilerVersion'],
                                 motionRendererVersion=config['motionRendererVersion'],motionFontFingerprint=config['motionFontFingerprint'])
    value = {'fingerprintVersion':'input-v1', 'configuration':configuration,
             'inputs':[input_semantic(row) for row in snapshot['resolvedInputs']]}
    return 'sha256:' + sha256(rfc8785.dumps(value)).hexdigest()
