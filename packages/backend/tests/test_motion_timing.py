"""Timing is bounded observational data, independent of pixels and input identity."""
from opendirector_backend.modules.motion.timing import FrameTimings


def test_frame_timings_accumulate_distinct_browser_phases_and_round_trip_remainder():
    stats=FrameTimings()
    stats.add(dict(metrics=dict(drawMilliseconds=2,pngMilliseconds=3,hashMilliseconds=1)),40,10)
    stats.add(dict(metrics=dict(drawMilliseconds=1,pngMilliseconds=2,hashMilliseconds=1)),60,8)
    assert stats.statistics()==dict(frames=2,bytes=100,frameRoundTripMilliseconds=18,
        drawMilliseconds=3,pngMilliseconds=5,hashMilliseconds=2,transportAndWaitMilliseconds=8)
    copy=stats.statistics();copy['frames']=999
    assert stats.statistics()['frames']==2


def test_invalid_observations_cannot_make_negative_or_nonfinite_timings():
    stats=FrameTimings()
    stats.add(dict(metrics=dict(drawMilliseconds=float('nan'),pngMilliseconds=-1,hashMilliseconds=True)),1,5)
    assert stats.statistics()['transportAndWaitMilliseconds']==5
    assert stats.statistics()['drawMilliseconds']==stats.statistics()['pngMilliseconds']==stats.statistics()['hashMilliseconds']==0
