"""Registered display-size policies. Coordinates describe the content frame, not the title."""
from copy import deepcopy
from math import isfinite,isclose

from opendirector_contracts import ContractError


def initial_size(profile):
    return deepcopy(profile.get('sizing',{}).get('initialSize',{'width':300,'height':300}))


def normalize_size(node,view,profile):
    result=deepcopy(node);policy=profile.get('sizing')
    if policy is None:return result
    presentation=result['presentation'];base=presentation.setdefault('initialSize',initial_size(profile))
    if policy['mode']=='free':return result
    width,height=base['width'],base['height']
    if policy['mode']=='timeline_tracks':
        from ..timeline.layout import overview_height
        doc=view.get('editorDocuments',node['binding']['documentId'])
        subtitles=[view.get('editorDocuments',identity) for identity in doc['data']['subtitleDocumentIds']]
        height=overview_height(doc['data'],subtitles,policy['timelineLayout'])
    if policy['mode']=='content_aspect' and node['currentResultVersionId']:
        selected=view.get('resultVersions',node['currentResultVersionId'])
        asset=view.get('assets',selected['asset']['assetId']);metadata=asset['metadata']
        from ..models.output_sizing import display_size
        w,h=display_size(metadata)
        width,height=w*policy.get('displayScale',.4),h*policy.get('displayScale',.4)
    elif policy['mode']=='content_aspect':
        output_job=next((j for j in view.state['jobs'] if j.get('outputNodeId')==node['id']),None)
        if output_job:
            from ..jobs.render_products import output_dimensions
            snapshot=view.get('inputSnapshots',output_job['inputSnapshotId']);output=output_dimensions(snapshot)
            presentation.update(width=output['width']*policy.get('displayScale',.4),height=output['height']*policy.get('displayScale',.4))
            return result
        from ..models.output_sizing import estimate,IMAGE_KEY,VIDEO_KEY
        spec=next((s for s in view.state['generationSpecs'] if s['ownerNodeId']==node['id']),None)
        from ..motion.parameters import KEY as MOTION_KEY
        parameters=spec['parameters'] if spec and spec['parameterSchemaKey'] in {IMAGE_KEY,VIDEO_KEY,MOTION_KEY} else {}
        # Adaptive output is not promised by the provider. A stable placeholder
        # avoids layout writes cascading whenever a followed reference changes.
        predicted=estimate(node['kind'],parameters)
        width,height=predicted['width']*policy.get('displayScale',.4),predicted['height']*policy.get('displayScale',.4)
    if not all(isfinite(n) and 0<n<=9007199254740991 for n in [width,height]):
        raise ContractError('UNSUPPORTED_NODE_DIMENSIONS','素材比例超出画布布局范围。')
    presentation.update(width=width,height=height)
    return result


def size_matches(node,view,profile):
    desired=normalize_size(node,view,profile)['presentation'];actual=node['presentation']
    return all(isclose(actual[key],desired[key],rel_tol=1e-10,abs_tol=1e-8) for key in ['width','height'])


def normalize_node(tx,node_id):
    from ..projects.records import ProjectView
    from .commands import update
    node=tx.get('nodes',node_id)
    normalized=tx.store.registry.normalize_record('nodes',node,ProjectView(tx.snapshot()))
    if normalized['presentation']!=node['presentation']:
        update(tx,'nodes',node,{'presentation':normalized['presentation']})
