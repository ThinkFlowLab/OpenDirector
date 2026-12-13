"""Local media operation semantics shared by admission, CLI and execution."""
from fractions import Fraction
from opendirector_contracts import ContractError

VERSION='local-media-v1'
TICKS=1000000

def duration(metadata):
    d=metadata['duration']
    return Fraction(d['ticks'],d['ticksPerSecond'])

def validate_operation(kind,metadata,operation):
    key=operation['key']
    if key=='image.transform':
        if kind!='image':raise ContractError('EDIT_SOURCE_KIND','该工具只接受图片。')
        w,h=metadata['width'],metadata['height']
        ratio=metadata.get('displayAspectRatio')
        if ratio and Fraction(ratio['numerator'],ratio['denominator'])==Fraction(h,w) and w!=h:w,h=h,w
        if operation['rotation'] in (90,270):w,h=h,w
        r=operation['rectangle']
        if r['x']+r['width']>w or r['y']+r['height']>h:
            raise ContractError('CROP_OUT_OF_BOUNDS','裁剪区域超出图片范围。')
        return operation['rotation']!=0 or operation['flipHorizontal'] or operation['flipVertical'] or r!={'x':0,'y':0,'width':w,'height':h}
    if key=='media.trim':
        if kind not in ('video','audio'):raise ContractError('EDIT_SOURCE_KIND','该工具只接受视频或音频。')
        start,end=Fraction(operation['sourceIn'],TICKS),Fraction(operation['sourceOut'],TICKS)
        if start<0 or end>duration(metadata) or start>=end:raise ContractError('SOURCE_OUT_OF_BOUNDS','裁剪区间超出源文件范围。')
        if end-start<1:raise ContractError('EDIT_TOO_SHORT','裁剪保留时长不能少于 1 秒。')
        return start!=0 or operation['sourceOut']!=int(duration(metadata)*TICKS)
    if key=='video.extract_frames':
        if kind!='video':raise ContractError('EDIT_SOURCE_KIND','只有视频支持取帧。')
        if any(Fraction(t,TICKS)>=duration(metadata) for t in operation['positions']):
            raise ContractError('SOURCE_OUT_OF_BOUNDS','取帧位置必须对应视频内的有效画面。')
        return True
    raise ContractError('EDIT_OPERATION_UNSUPPORTED','不支持该编辑操作。')
