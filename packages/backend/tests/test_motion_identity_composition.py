"""Identity composition preserves exact straight-alpha pixels without reencoding."""
from io import BytesIO
from PIL import Image
import pytest
from opendirector_backend.modules.timeline.composition import motion_tile


def source():
    image=Image.new('RGBA',(64,36))
    image.putdata([(x*3%256,y*7%256,(x+y)*5%256,(x+y)%255+1) for y in range(36) for x in range(64)])
    output=BytesIO();image.save(output,format='PNG');return output.getvalue()


@pytest.mark.parametrize('position',[(0,0),(300,80)])
def test_exact_identity_keeps_png_and_low_alpha_rgb_bytes(position,monkeypatch):
    raw=source();x,y=position;box=dict(x=x,y=y,width=64,height=36);tile={**box,'scene':box}
    def no_conversion(*args,**kwargs):raise AssertionError('Identity may not decode and convert image pixels')
    monkeypatch.setattr(Image.Image,'convert',no_conversion)
    assert motion_tile(raw,dict(width=64,height=36),tile) is raw


@pytest.mark.parametrize('box,tile',[
    (dict(x=0,y=0,width=128,height=72),dict(x=0,y=0,width=128,height=72)),
    (dict(x=-10,y=0,width=64,height=36),dict(x=0,y=0,width=54,height=36)),
    (dict(x=0,y=0,width=64,height=36),dict(x=0,y=0,width=50,height=30)),
])
def test_resampling_and_crop_still_use_premultiplied_geometry(box,tile):
    raw=source();result=motion_tile(raw,dict(width=64,height=36),{**tile,'scene':box})
    assert result!=raw and Image.open(BytesIO(result)).size==(tile['width'],tile['height'])


def test_identity_still_rejects_mismatched_source_dimensions():
    box=dict(x=0,y=0,width=65,height=36)
    with pytest.raises(ValueError):motion_tile(source(),dict(width=65,height=36),{**box,'scene':box})
