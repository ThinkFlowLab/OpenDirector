from bisect import bisect_left
from functools import lru_cache
from math import atan, dist, hypot, isfinite, pi, tan

_AXES = ('x', 'y', 'z')
_STEPS = 96


def _point(shape, t):
    u = 1 - t
    weights = (u**3, 3*u*u*t, 3*u*t*t, t**3)
    return tuple(sum(w*v for w, v in zip(weights, axis)) for axis in zip(*shape))


@lru_cache(maxsize=512)
def _curve(before, start, end, after):
    outgoing = tuple(a+(b-p)/6 for p, a, b in zip(before, start, end))
    incoming = tuple(b+(a-q)/6 for a, b, q in zip(start, end, after))
    shape = (start, outgoing, incoming, end)
    if not all(isfinite(v) for point in shape for v in point):
        return None
    x, y, z = (b-a for a, b in zip(start, end))

    def bend(point):
        i, j, k = (b-a for a, b in zip(start, point))
        return hypot(y*k-z*j, z*i-x*k, x*j-y*i)

    if max(bend(outgoing), bend(incoming)) <= 1e-9 * max(1, hypot(x, y, z)):
        return None
    previous = start
    lengths = [0.]
    for step in range(1, _STEPS+1):
        point = _point(shape, step/_STEPS)
        lengths.append(lengths[-1] + dist(previous, point))
        previous = point
    if not isfinite(lengths[-1]) or lengths[-1] <= 0:
        return None
    return shape, lengths


def interpolate(channel, keys, index, progress):
    left = keys[index]['value']
    if progress <= 0:
        return left
    right = keys[index+1]['value']
    if progress >= 1:
        return right
    if channel == 'roll':
        return left + ((right-left+pi) % (2*pi)-pi)*progress
    if channel == 'focalLength':
        a, b = (12/tan(fov*pi/360) for fov in (left, right))
        return 360*atan(12/(a+(b-a)*progress))/pi
    before = index if keys[index].get('manualBoundary') else max(0, index-1)
    after = index+1 if keys[index+1].get('manualBoundary') else min(len(keys)-1, index+2)
    curve = _curve(*(tuple(keys[i]['value'][k] for k in _AXES)
                     for i in (before, index, index+1, after)))
    if curve:
        shape, lengths = curve
        wanted = lengths[-1]*progress
        hi = bisect_left(lengths, wanted, lo=1)
        span = lengths[hi]-lengths[hi-1]
        fraction = (wanted-lengths[hi-1])/span if span else 0
        point = _point(shape, (hi-1+fraction)/_STEPS)
        if all(map(isfinite, point)):
            return dict(zip(_AXES, point))
    return {k: left[k]+(right[k]-left[k])*progress for k in _AXES}


def spatial_impact_start(keys, boundary, start, desired):
    index = next((i for i, k in enumerate(keys) if k['time'] == boundary), None)
    if not index or keys[index].get('manualBoundary') or keys[index].get('holdIncoming'):
        return boundary
    left, right = keys[index-1], keys[index]
    if left['value'] == right['value']:
        return boundary
    old = keys[index+1]['value'] if index+1 < len(keys) else right['value']
    new = desired if boundary < start else right['value']
    if old == new:
        return boundary
    before = left if index == 1 or left.get('manualBoundary') else keys[index-2]
    for neighbour in (old, new):
        if _curve(*(tuple(point[k] for k in _AXES) for point in
                    (before['value'], left['value'], right['value'], neighbour))):
            return left['time']
    return boundary
