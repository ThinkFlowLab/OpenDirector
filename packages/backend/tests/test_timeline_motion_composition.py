from io import BytesIO
from PIL import Image
from opendirector_backend.modules.timeline.composition import composition_intervals,motion_tile_box,motion_tile
from opendirector_backend.modules.timeline.rules import TICKS,FRAME,motion_placement


def row(**pose):
    return {'width':320,'height':180,'transform':{'x':-10.5,'y':2.5,'scale':1.25,**pose}}


def test_intervals_keep_native_source_and_motion_local_time_across_cuts():
    plan={'duration':6*TICKS,'output':{'backgroundColor':'#000000'},
          'visual':[{'kind':'video','start':0,'end':3*TICKS,'sourceIn':10*TICKS,'sourceOut':13*TICKS},
                    {'kind':'image','start':3*TICKS,'end':4*TICKS}],
          'motion':[{'start':TICKS,'end':5*TICKS,'sourceIn':2*TICKS,'sourceOut':6*TICKS}]}
    intervals=list(composition_intervals(plan))
    assert [(v['start']//TICKS,v['end']//TICKS) for v,_ in intervals]==[(0,1),(1,3),(3,4),(4,5),(5,6)]
    assert intervals[1][0]['sourceIn']==11*TICKS and intervals[1][0]['sourceOut']==13*TICKS
    assert intervals[1][1] is intervals[2][1]
    assert intervals[2][1]['sourceIn']+intervals[2][0]['start']-intervals[2][1]['start']==4*TICKS
    assert intervals[3][0]['kind']=='color' and intervals[-1][1] is None


def test_visible_tile_is_bounded_for_large_scales_and_preserves_half_alpha():
    source=BytesIO();Image.new('RGBA',(320,180),(255,0,0,128)).save(source,format='PNG')
    motion=row(x=-10.5,y=2.5,scale=100)
    tile=motion_tile_box(motion,{'width':1920,'height':1080})
    assert tile['width']==1920 and tile['height']==1077
    raw=motion_tile(source.getvalue(),motion,tile)
    with Image.open(BytesIO(raw)) as rendered:
        assert rendered.size==(1920,1077) and rendered.getpixel((100,100))==(255,0,0,128)
    assert motion_tile_box(row(x=1920),{'width':1920,'height':1080}) is None
    assert motion_placement(320,180,{'x':-.5,'y':2.5,'scale':.501})=={'x':0,'y':3,'width':160,'height':90}


def test_premultiplied_resampling_does_not_dark_fringe_transparent_red_edges():
    image=Image.new('RGBA',(320,180),(0,0,0,0));image.paste((255,0,0,128),(20,20,100,100))
    source=BytesIO();image.save(source,format='PNG');motion=row(x=0,y=0,scale=.537)
    raw=motion_tile(source.getvalue(),motion,motion_tile_box(motion,{'width':320,'height':180}))
    with Image.open(BytesIO(raw)) as result:
        samples=[p for p in result.get_flattened_data() if 5<p[3]<128]
        assert samples and all(p[0]>245 and p[1]==p[2]==0 for p in samples)
