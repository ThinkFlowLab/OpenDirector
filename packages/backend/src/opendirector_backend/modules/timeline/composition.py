"""Pure interval splitting; native source clocks stay owned by video intake."""
from copy import deepcopy
from io import BytesIO
from PIL import Image
from .rules import motion_placement


def composition_intervals(plan):
    boundaries=sorted({0,plan['duration'],*[v[k] for v in plan['visual'] for k in ('start','end')],
                       *[m[k] for m in plan['motion'] for k in ('start','end')]})
    visual_index=motion_index=0
    for start,end in zip(boundaries,boundaries[1:]):
        if start>=plan['duration'] or start==end:continue
        while visual_index<len(plan['visual']) and plan['visual'][visual_index]['end']<=start:visual_index+=1
        while motion_index<len(plan['motion']) and plan['motion'][motion_index]['end']<=start:motion_index+=1
        visual=plan['visual'][visual_index] if visual_index<len(plan['visual']) and plan['visual'][visual_index]['start']<=start else None
        clip=deepcopy(visual) if visual else {'kind':'color','color':plan['output']['backgroundColor']}
        if visual and clip['kind']=='video':
            clip['sourceIn']=visual['sourceIn']+start-visual['start']
            clip['sourceOut']=min(visual['sourceOut'],visual['sourceIn']+end-visual['start'])
        clip.update(start=start,end=end)
        motion=plan['motion'][motion_index] if motion_index<len(plan['motion']) and plan['motion'][motion_index]['start']<=start else None
        yield clip,motion


def motion_tile_box(row, output):
    box=motion_placement(row['width'],row['height'],row['transform'])
    x,y=max(0,box['x']),max(0,box['y'])
    right,bottom=min(output['width'],box['x']+box['width']),min(output['height'],box['y']+box['height'])
    return None if x>=right or y>=bottom else {'x':x,'y':y,'width':right-x,'height':bottom-y, 'scene':box}


def motion_tile(raw, row, tile):
    """Resample only visible output pixels, avoiding scale=100 oversized rasters.

    PNG is straight alpha. Interpolate premultiplied channels, convert back once,
    then let FFmpeg perform one straight-alpha overlay above the main picture.
    """
    box=tile['scene'];sx,sy=row['width']/box['width'],row['height']/box['height']
    with Image.open(BytesIO(raw)) as source:
        if source.size!=(row['width'],row['height']):raise ValueError('动效供帧尺寸与冻结分镜不符。')
        # Native ports have already checked PNG identity and dimensions. Keep the
        # original straight-alpha bytes when the whole tile is unchanged; even a
        # premultiply/unpremultiply roundtrip can quantize low-alpha edge RGB.
        if (source.format=='PNG' and source.mode in {'RGB','RGBA'} and
                box['width']==row['width'] and box['height']==row['height'] and
                tile['width']==row['width'] and tile['height']==row['height'] and
                tile['x']==box['x'] and tile['y']==box['y']):return raw
        rgba=source.convert('RGBA')
        try:
            premultiplied=rgba.convert('RGBa')
            try:
                with premultiplied.transform((tile['width'],tile['height']),Image.Transform.AFFINE,
                    (sx,0,(tile['x']-box['x'])*sx,0,sy,(tile['y']-box['y'])*sy),Image.Resampling.BICUBIC) as resized:
                    with resized.convert('RGBA') as result:
                        buffer=BytesIO();result.save(buffer,format='PNG');return buffer.getvalue()
            finally:premultiplied.close()
        finally:rgba.close()
