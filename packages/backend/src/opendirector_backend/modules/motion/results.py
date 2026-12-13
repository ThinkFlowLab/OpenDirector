"""Stable standalone-export identity, shared by storage and future executors."""
from ..jobs.results import identity

def selected_frames(output):
    return output.get('frames',[output.get('frame')])

def expected_outputs(snapshot):
    output=snapshot['configuration'].get('output',{})
    return len(selected_frames(output)) if output.get('delivery')=='image_node' else 1

def image_node_id(job_id,index=0):
    return identity(job_id,'motion-image-node/'+str(index))

from ..jobs.render_products import video_node_id


def is_video_output(job, snapshot, result):
    output=snapshot['configuration'].get('output',{'delivery':'video_node'})
    kind='image' if output['delivery']=='image_node' else 'video'
    index=result['outputIndex'];nid=image_node_id(job['id'],index) if kind=='image' else video_node_id(job['id'])
    return (job['kind'] == 'motion_render' and index in range(expected_outputs(snapshot))
            and output['delivery']!='download' and result['nodeId'] == nid
            and result['asset']['kind'] == kind and result['kind'] == 'rendered'
            and result['sourceResultVersionId'] == snapshot['configuration']['sourceResultVersionId'])
