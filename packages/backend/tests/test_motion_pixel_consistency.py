from io import BytesIO
import pytest
from PIL import Image
from opendirector_contracts import ContractError
from opendirector_backend.modules.motion.pixel_consistency import compare_frames


def png(image,level=6):
    out=BytesIO();image.save(out,format='PNG',compress_level=level);return out.getvalue()


def test_compression_and_sparse_glyph_rounding_preserve_pixel_evidence():
    a=Image.new('RGBA',(640,360),(20,30,40,255));b=a.copy()
    assert not compare_frames(png(a,0),png(a,9),0)['byteExact']
    for x in range(16):b.putpixel((x,0),(22,31,40,255))
    checked=compare_frames(png(a),png(b),15)
    assert checked['changedPixels']==16 and checked['maxChannelDifference']==2


@pytest.mark.parametrize('change', ['alpha','moved','broad','size'])
def test_alpha_actual_motion_and_broad_drift_are_never_accepted(change):
    a=Image.new('RGBA',(640,360),(20,30,40,255));b=a.copy()
    if change=='alpha':b.putpixel((0,0),(20,30,40,254))
    elif change=='moved':b.putpixel((0,0),(255,255,255,255))
    elif change=='broad':b=Image.new('RGBA',a.size,(21,30,40,255))
    else:b=Image.new('RGBA',(641,360),(20,30,40,255))
    with pytest.raises(ContractError,match='MOTION_NONDETERMINISTIC'):compare_frames(png(a),png(b),0)
