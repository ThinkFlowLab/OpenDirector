"""Bounded RGBA8 raster equivalence for repeated arbitrary-frame probes.

Canvas glyph caches can differ by 1–2 RGB levels on a few edge pixels even on
the same software surface. Alpha, dimensions and meaningful changes stay exact.
This is not a source/security check or a general perceptual quality threshold.
"""
from io import BytesIO
from PIL import Image, ImageChops
from opendirector_contracts import ContractError

VERSION='rgba8-aa-v1'


def compare_frames(first,second,frame):
    result=dict(frame=frame,comparisonVersion=VERSION,byteExact=first==second,
                maxChannelDifference=0,changedPixels=0)
    if first==second:return result
    with Image.open(BytesIO(first)) as a,Image.open(BytesIO(second)) as b:
        if a.size!=b.size or a.width*a.height>8294400:
            raise ContractError('MOTION_NONDETERMINISTIC','重复试绘的尺寸不一致。')
        a,b=a.convert('RGBA'),b.convert('RGBA')
        diff=ImageChops.difference(a,b);red,green,blue,alpha=diff.split()
        if alpha.getbbox() is not None:
            raise ContractError('MOTION_NONDETERMINISTIC','重复试绘的透明度不一致。')
        changed=ImageChops.lighter(ImageChops.lighter(red,green),blue)
        histogram=changed.histogram();count=sum(histogram[1:]);maximum=changed.getextrema()[1]
        # At most 0.01% of pixels (minimum 16 for small canvases), with no
        # alpha change and at most two 8-bit RGB levels. Frame-wide drift or
        # even a single visibly moved pixel is still rejected.
        limit=max(16,a.width*a.height//10000)
        if maximum>2 or count>limit:
            raise ContractError('MOTION_NONDETERMINISTIC',f'重复试绘像素超出栅格误差上限：最大通道差 {maximum}，变化像素 {count}/{limit}。')
        result.update(maxChannelDifference=maximum,changedPixels=count)
        return result
