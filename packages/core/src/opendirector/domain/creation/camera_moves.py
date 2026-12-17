"""Shared effective-animation admission and reviewed replacement for camera moves."""
from math import floor, hypot, isfinite, sin, cos, pi, atan2, tan, atan
from bisect import bisect_right
from operator import itemgetter
from uuid import UUID
from .camera_interpolation import interpolate, spatial_impact_start
from opendirector.domain.camera_move_errors import CAMERA_MOVE_MESSAGES, camera_move_conflict_message
from opendirector.domain.creation.validation import ContractError

PRESET_NAMES = {'push-in': ('推近', 'Push in'), 'pull-out': ('拉远', 'Pull out'), 'lateral': ('横移', 'Lateral'), 'rise': ('上升', 'Rise'), 'descend': ('下降', 'Descend'), 'orbit': ('环绕', 'Orbit'), 'half-arc': ('半弧', 'Half arc'), 'pan-left': ('向左摇摄','Pan left'), 'pan-right': ('向右摇摄','Pan right'), 'tilt': ('俯仰','Tilt'), 'roll': ('滚转','Roll'), 'dolly-zoom': ('滑动变焦','Dolly zoom')}
ANGULAR = {'pan-left','pan-right','tilt'}
ORBITS = {'orbit', 'half-arc'}
TRANSLATIONS = {'lateral', 'rise', 'descend'}
CAMERA_MOVE_PRESETS = tuple(dict(id=preset, algorithmVersion=1,
    nameKey=f'cameraMove.{preset}', names=dict(zip(('zh-CN','en-US'), names)),
    controlledChannels=['position','target','focalLength'] if preset=='dolly-zoom' else ['roll'] if preset=='roll' else ['target'] if preset in ANGULAR else ['position', 'target'],
    parameters=dict(
        **(dict(anchor=dict(type='vector3',required=True,unit='m',default='starting-target',descriptions={'en-US':'Fixed optical-axis framing anchor, equal to starting target. Owns position, target and vertical FOV in degrees. Positive distance approaches anchor, negative retreats; FOV stays 1–179 degrees. Up and static roll remain independent.','zh-CN':'固定光轴构图锚点，须等于起始目标。控制位置、目标与以度为单位的垂直视场角。正位移朝向锚点，负位移远离；视场角保持 1–179 度。上方向与静态滚转保持独立。'})) if preset=='dolly-zoom' else {}),
        **(dict(angle=dict(type='number',required=True,min=-180,max=180,default=30,unit='deg')) if preset=='roll' else {}),
        **(dict(angle=dict(type='number',required=True,min=.1,max=89 if preset=='tilt' else 180,default=30,unit='deg',descriptions={'en-US':'Rotate captured sightline about world Y (pan) or captured horizontal right (tilt). Target offset follows effective position; position and lens remain independent.','zh-CN':'摇摄绕世界 Y 轴，俯仰绕捕获的水平右轴旋转视线；目标偏移跟随实际位置，位置和镜头保持独立。'}),**(dict(tiltDirection=dict(type='string',required=True,enum=['up','down'],default='up')) if preset=='tilt' else {})) if preset in ANGULAR else {}),
        **(dict(center=dict(type='vector3', required=True, unit='m', default='starting-target'), orbitDirection=dict(type='string', required=True, enum=['clockwise','counterclockwise'], default='clockwise'), sweep=dict(type='number', required=True, min=180 if preset=='half-arc' else .1, max=180 if preset=='half-arc' else 360, default=180 if preset=='half-arc' else 90, unit='deg')) if preset in ORBITS else {}), **(dict(distance=dict(type='number', default=1, min=-10000 if preset=='dolly-zoom' else .001, max=10000, unit='m', shortcuts=[.5,1,2], **(dict(minMagnitude=.001) if preset=='dolly-zoom' else {}))) if preset not in ORBITS | ANGULAR | {'roll'} else {}),
        **(dict(viewingPolicy=dict(type='string', enum=['fixed-target','parallel-sightline'], default='fixed-target', required=True)) if preset in TRANSLATIONS else {}),
        **(dict(direction=dict(type='string', enum=['left','right'], default='right', required=True)) if preset == 'lateral' else {})))
    for preset, names in PRESET_NAMES.items())


def controlled_channels(clip):
    return next((preset['controlledChannels'] for preset in CAMERA_MOVE_PRESETS
                 if preset['id'] == clip['presetId'] and preset['algorithmVersion'] == clip['algorithmVersion']), [])


def relative_angular_join(clip, has_previous):
    """A first zero-time angular recipe joins the absolute static target."""
    return clip['presetId'] in ANGULAR and (has_previous or clip['start'] > 0)


def angular_basis(clip):
    """Rodrigues coefficients a*cos(t)+b*sin(t)+c for the captured sightline."""
    pose=clip['startingPose']
    f=[pose['target'][axis]-pose['position'][axis] for axis in ('x','y','z')]
    horizontal=hypot(f[0],f[2])
    axis=[-f[2]/horizontal,0,f[0]/horizontal] if clip['presetId']=='tilt' and horizontal>1e-6 else [0,1,0]
    dot=sum(x*y for x,y in zip(axis,f))
    c=[x*dot for x in axis]
    a=[x-y for x,y in zip(f,c)]
    b=[axis[1]*f[2]-axis[2]*f[1],axis[2]*f[0]-axis[0]*f[2],axis[0]*f[1]-axis[1]*f[0]]
    angle=(clip['parameters'].get('angle') or 0)*pi/180*(-1 if clip['presetId']=='pan-right' or (clip['presetId']=='tilt' and clip['parameters'].get('tiltDirection')=='down') else 1)
    return a,b,c,angle,hypot(*f),horizontal


def rotation_dot_maximum(a,b,c,angle):
    critical=atan2(b,a)
    angles=[0,angle]+[critical+k*pi for k in range(-3,4) if min(0,angle)<=critical+k*pi<=max(0,angle)]
    return max(abs(a*cos(t)+b*sin(t)+c) for t in angles)


def safe_angular_geometry(camera,clip):
    """Exact static-up extrema; animated-up convex cone excludes every singularity."""
    parameters=clip['parameters']
    if parameters.get('angle') is None or not .1<=parameters['angle']<=(89 if clip['presetId']=='tilt' else 180) or (clip['presetId']=='tilt' and parameters.get('tiltDirection') not in {'up','down'}):
        return False
    a,b,c,angle,length,horizontal=angular_basis(clip)
    if not isfinite(length) or length<=1e-6 or horizontal<=1e-6:
        return False
    def dot(v): return v[1]
    maximum=rotation_dot_maximum(dot(a)/length,dot(b)/length,dot(c)/length,angle)
    if maximum>=1-1e-12:
        return False
    keys=camera['channels']['position']
    # The sampler subtracts endpoints before blending; guard that arithmetic too.
    if any(not isfinite(right['value'][axis]-left['value'][axis]) for left,right in zip(keys,keys[1:]) for axis in ('x','y','z')):
        return False
    positions=[camera['pose']['position']]+[k['value'] for k in keys]
    positions += [p for m in camera.get('moveClips',()) if (end := endpoint(m)) is not None for p in (m['startingPose']['position'],end['position'])]
    return all(isfinite(abs(p[axis])+length) and length>1e-6+64*2.220446049250313e-16*(abs(p[axis])+length) for p in positions for axis in ('x','y','z'))


def endpoint(clip):
    pose, parameters = clip['startingPose'], clip['parameters']
    if clip['presetId']=='roll':return dict(pose)
    if clip['presetId']=='dolly-zoom':return dolly_pose(clip,1)
    if clip['presetId'] in ANGULAR:
        a,b,c,angle,_,_=angular_basis(clip)
        return {**pose,'target':{axis:pose['position'][axis]+a[i]*cos(angle)+b[i]*sin(angle)+c[i] for i,axis in enumerate(('x','y','z'))}}
    if clip['presetId'] in ORBITS:
        center = parameters.get('center')
        if center is None or parameters.get('sweep') is None:
            return None
        angle=parameters['sweep']*pi/180*(1 if parameters.get('orbitDirection')=='clockwise' else -1)
        def rotate(point):
            x,z=point['x']-center['x'],point['z']-center['z']
            return dict(x=center['x']+x*cos(angle)+z*sin(angle),y=point['y'],z=center['z']-x*sin(angle)+z*cos(angle))
        return {**pose,'position':rotate(pose['position']),'target':rotate(pose['target'])}
    delta = {axis: pose['target'][axis]-pose['position'][axis] for axis in ('x','y','z')}
    if clip['presetId'] == 'lateral':
        length = hypot(delta['x'], delta['z'])
        if length <= 1e-6:
            return None
        sign = -1 if parameters.get('direction') == 'left' else 1
        direction = dict(x=-delta['z']/length*sign, y=0, z=delta['x']/length*sign)
    elif clip['presetId'] in {'rise', 'descend'}:
        direction = dict(x=0, y=1 if clip['presetId']=='rise' else -1, z=0)
    else:
        length = hypot(*delta.values())
        if length <= 1e-6:
            return None
        sign = 1 if clip['presetId']=='push-in' else -1
        direction = {axis: value/length*sign for axis,value in delta.items()}
    def translated(point):
        return {axis: point[axis]+direction[axis]*parameters['distance'] for axis in delta}
    return {**pose, 'position': translated(pose['position']),
            'target': translated(pose['target']) if clip['presetId'] in TRANSLATIONS and parameters.get('viewingPolicy') == 'parallel-sightline' else dict(pose['target'])}


def valid_geometry(clip):
    if clip['presetId']=='roll': return True
    if clip['presetId']=='dolly-zoom': return valid_dolly_geometry(clip)
    end = endpoint(clip)
    if end is None:
        return False
    if clip['presetId'] in ORBITS:
        center=clip['parameters'].get('center')
        if not center:
            return False
        separation=hypot(*(clip["startingPose"]["target"][axis]-clip["startingPose"]["position"][axis] for axis in ("x","y","z")))
        # Bound the complete circle and leave enough precision to represent its sightline.
        for point in (clip['startingPose']['position'], clip['startingPose']['target']):
            radius=hypot(point['x']-center['x'],point['z']-center['z'])
            end_y=point['y']
            scale=max(1,abs(center['x'])+radius,abs(center['z'])+radius,abs(point['y']),abs(end_y))
            if separation <= 1e-6 + 64 * 2.220446049250313e-16 * scale:
                return False
            if not all(isfinite(value) for value in (end_y, radius, center['x']+radius, center['x']-radius, center['z']+radius, center['z']-radius)):
                return False
        return bool(clip['parameters'].get('orbitDirection') in {'clockwise','counterclockwise'} and
            clip['parameters'].get('sweep') is not None and (clip['presetId']!='half-arc' or clip['parameters']['sweep']==180) and
            hypot(clip['startingPose']['position']['x']-center['x'],clip['startingPose']['position']['z']-center['z'])>1e-6)
    if clip['presetId'] in TRANSLATIONS and clip['parameters'].get('viewingPolicy') == 'parallel-sightline':
        return True
    pose = clip['startingPose']
    delta = [end['position'][axis]-pose['position'][axis] for axis in ('x','y','z')]
    toward = [pose['target'][axis]-pose['position'][axis] for axis in ('x','y','z')]
    squared_distance = sum(v*v for v in delta)
    if squared_distance == 0:
        return False
    nearest = max(0,min(1,sum(a*b for a,b in zip(toward,delta))/squared_distance))
    return hypot(*(a-b*nearest for a,b in zip(toward,delta))) > 1e-6

def safe_orbit_orientation(camera, clip):
    # The complete up interpolation is in its key-value hull. A common vertical
    # sign and separated cones prove non-collinearity at every yaw angle.
    pose = clip['startingPose']
    horizontal = hypot(pose['target']['x']-pose['position']['x'], pose['target']['z']-pose['position']['z'])
    vertical = abs(pose['target']['y']-pose['position']['y'])
    return horizontal > 1e-6 and isfinite(horizontal + vertical)

def safe_linear_orientation(camera, clip):
    """Separate the whole bilinear view/up hull from zero, including endpoint holds.

    A straight recipe's gaze is a segment. Up interpolation stays in its key
    hull (progress is bounded), so every cross product is a convex combination
    of the endpoint/key cross products. A separating plane proves the complete
    path, without checking selected times. For static up the witness is the
    exact nearest point of the cross-product segment.
    """
    axes = ('x', 'y', 'z')
    poses = (clip['startingPose'], endpoint(clip))
    gazes = [[pose['target'][a]-pose['position'][a] for a in axes] for pose in poses]
    ups = [[0, 1, 0]]
    lengths = [hypot(*v) for v in gazes + ups]
    if any(not isfinite(n) or n <= 1e-6 for n in lengths):
        return False
    # Positive scaling preserves the generated cone, while removing magnitude
    # from orientation tolerances. The raw interpolator is checked separately.
    gazes = [[v/lengths[i] for v in gaze] for i, gaze in enumerate(gazes)]
    ups = [[v/lengths[i+2] for v in up] for i, up in enumerate(ups)]
    def cross(a, b):
        return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
    first, last = (cross(gaze, ups[0]) for gaze in gazes)
    delta = [b-a for a, b in zip(first, last)]
    squared = sum(v*v for v in delta)
    nearest = max(0, min(1, -sum(a*b for a, b in zip(first, delta))/squared)) if squared else 0
    witness = [a+nearest*b for a, b in zip(first, delta)]
    norm = hypot(*witness)
    if norm <= 1e-6:
        return False
    witness = [v/norm for v in witness]
    return all(sum(a*b for a, b in zip(witness, cross(gaze, up))) > 1e-6 for gaze in gazes for up in ups)


def primitive_issue(clip):
    """Validate every recipe before another recipe can inspect its derived path.

    Cross-clip orientation and seam proofs may read later clips. A malformed
    later path must yield a business issue rather than an unchecked derived read.
    """
    preset, parameters = clip['presetId'], clip['parameters']
    if preset not in PRESET_NAMES or clip['algorithmVersion'] != 1:
        return 'camera_move_unsupported'
    distance=parameters.get('distance',1)
    if not isfinite(distance) or abs(distance)>10000 or (abs(distance)<.001 if preset=='dolly-zoom' else distance<.001):
        return 'camera_move_geometry'
    angle = parameters.get('angle')
    if angle is not None and not (.1 <= angle <= 180 if preset != 'roll' else -180 <= angle <= 180):
        return 'camera_move_geometry'
    if preset in ANGULAR:
        if angle is None or angle > (89 if preset == 'tilt' else 180) or (preset == 'tilt' and parameters.get('tiltDirection') not in {'up', 'down'}):
            return 'camera_move_geometry'
        _, _, _, _, length, horizontal = angular_basis(clip)
        if not isfinite(length) or length <= 1e-6 or horizontal <= 1e-6:
            return 'camera_move_geometry'
    elif not valid_geometry(clip):
        return 'camera_move_geometry'
    if (preset in TRANSLATIONS and parameters.get('viewingPolicy') not in {'fixed-target', 'parallel-sightline'}) or (preset == 'lateral' and parameters.get('direction') not in {'left', 'right'}):
        return 'camera_move_geometry'
    return None


def camera_move_issue(stage):
    identities = set()
    for camera in stage['cameras']:
        previous = None
        if camera.get('moveClips') and not finite_vector_interpolation(camera):
            return 'camera_move_geometry',camera['moveClips'][0]['id']
        for clip in camera.get('moveClips', ()):
            issue = primitive_issue(clip)
            if issue:
                return issue, clip['id']
        for clip in sorted(camera.get('moveClips', ()), key=lambda clip: clip['start']):
            if clip['id'] in identities or clip['presetId'] not in PRESET_NAMES or clip['algorithmVersion'] != 1:
                return 'camera_move_unsupported', clip['id']
            identities.add(clip['id'])
            start, duration = clip['start'], clip['duration']
            if not all(isfinite(t) for t in (start,duration)) or start < 0 or duration+1e-8 < 1/stage['fps'] or start+duration > stage['duration']+1e-8:
                return 'camera_move_timing', clip['id']
            if previous and previous['start']+previous['duration'] > start+1e-8:
                return 'camera_move_overlap', clip['id']
            channels = controlled_channels(clip)
            pose = clip['startingPose']
            length = hypot(*(pose['target'][axis]-pose['position'][axis] for axis in ('x','y','z')))
            if (not isfinite(length) or length <= 1e-6 or
                (clip['presetId'] in TRANSLATIONS and clip['parameters'].get('viewingPolicy') not in {'fixed-target','parallel-sightline'}) or
                (clip['presetId']=='lateral' and clip['parameters'].get('direction') not in {'left','right'}) or (not safe_angular_geometry(camera,clip) if clip['presetId'] in ANGULAR else not valid_geometry(clip)) or
                (clip['presetId'] in ORBITS and not safe_orbit_orientation(camera,clip)) or
                (clip['presetId']=='dolly-zoom' and not safe_dolly_orientation(clip)) or
                (clip['presetId'] in TRANSLATIONS | {'push-in', 'pull-out'} and not safe_linear_orientation(camera,clip))):
                return 'camera_move_geometry', clip['id']
            if any((k.get('manualBoundary') or k.get('holdIncoming')) and start<k['time']<start+duration for ch in channels for k in camera['channels'][ch]):
                return 'camera_move_animation', clip['id']
            if animation_impact(camera, clip, stage['duration'])['channels']:
                return 'camera_move_animation', clip['id']
            for channel in channels:
                resume = manual_resume_time(camera, clip, channel)
                anchor = _manual_anchor_values(camera, clip, channel, resume)
                if anchor is not None and not values_equal(channel, anchor[0], anchor[1]):
                    return 'camera_move_seam', clip['id']
            expected = effective_pose({**camera,'moveClips':[c for c in camera.get('moveClips',()) if c['start']<start]},start)
            if 'focalLength' in channels and abs(pose['fov']-expected['fov'])>1e-6:
                return 'camera_move_seam',clip['id']
            relative = relative_angular_join(clip, previous is not None)
            if any(abs((pose[channel][axis]-(pose['position'][axis] if relative and channel=='target' else 0))-(expected[channel][axis]-(expected['position'][axis] if relative and channel=='target' else 0))) > 1e-6 for channel in channels if channel in {'position','target'} for axis in ('x','y','z')):
                return 'camera_move_seam', clip['id']
            if 'roll' in channels and abs(pose['roll']-expected['roll']) > 1e-6:
                return 'camera_move_seam', clip['id']
            previous = clip
    return None

def normalize_camera_moves(stage):
    # Nanosecond precision retains fractional frame durations while removing float noise.
    for camera in stage['cameras']:
        for clip in camera.get('moveClips', ()):
            for field in ('start', 'duration'):
                value = clip[field]
                if isfinite(value) and value >= 0 and isfinite(value * 1_000_000_000):
                    clip[field] = floor(value * 1_000_000_000 + .5) / 1_000_000_000
    return stage

def validate_camera_moves(stage, document_id):
    # Report every affected identity at the shared document write boundary.
    # The duration command judges the applied (Storyboard-clamped) duration.
    conflicts = [dict(cameraId=camera['id'], clipId=clip['id'])
                 for camera in stage['cameras'] for clip in camera.get('moveClips', ())
                 if not all(isfinite(t) for t in (clip['start'], clip['duration']))
                 or clip['start'] < 0 or clip['duration'] + 1e-8 < 1 / stage['fps']
                 or clip['start'] + clip['duration'] > stage['duration'] + 1e-8]
    if conflicts:
        identities = (f"{item['cameraId']}/{item['clipId']}" for item in conflicts)
        raise ContractError('camera_move_timing', camera_move_conflict_message(CAMERA_MOVE_MESSAGES['camera_move_timing'][0], identities),
                            UUID(str(document_id)), field=f"data.cameras.moveClips.{conflicts[0]['clipId']}",
                            camera_move_conflicts=conflicts)
    issue = camera_move_issue(stage)
    if issue:
        code, identity = issue
        detail = next((d for camera in stage['cameras'] for d in seam_details(camera) if d['clipId']==identity), None) if code=='camera_move_seam' else None
        suffix = f".{detail['channel']}@{detail['time']}s" if detail else ''
        raise ContractError(code, CAMERA_MOVE_MESSAGES[code][0], UUID(str(document_id)), field=f'data.cameras.moveClips.{identity}{suffix}')


def sample_channel(camera, channel, time):
    """Manual vector/FOV channel at absolute time, with the shared Bezier timing semantics."""
    keys = camera['channels'][channel]
    if not keys:
        return camera['pose']['fov'] if channel == 'focalLength' else camera['pose'].get(channel, 0)
    index = bisect_right(keys, time, key=itemgetter('time')) - 1
    if index < 0:
        return keys[0]['value']
    left = keys[index]
    if index == len(keys)-1 or time == left['time'] or keys[index+1].get('holdIncoming'):
        return left['value']
    right = keys[index+1]
    progress = (time-left['time'])/(right['time']-left['time'])
    transition = left.get('transition')
    if 0 < progress < 1 and transition and transition['kind'] == 'bezier':
        x1, y1, x2, y2 = transition['controlPoints']
        def cubic(a, b, t):
            return 3*(1-t)*(1-t)*t*a + 3*(1-t)*t*t*b + t*t*t
        low, high = 0, 1
        for _ in range(40):
            midpoint = (low+high)/2
            if cubic(x1, x2, midpoint) < progress:
                low = midpoint
            else:
                high = midpoint
        progress = cubic(y1, y2, (low+high)/2)
    return interpolate(channel, keys, index, progress)


def sample_lens(camera, time):
    return sample_channel(camera, 'focalLength', time)


def apply_starting_composition(camera, clip):
    """Explicit static composition edit; never erase animated/manual evidence."""
    if any(other['id'] != clip['id'] and other['start'] <= clip['start']
           for other in camera.get('moveClips', ())):
        return 'camera_move_seam', clip['id']
    changes = {}
    old = next((old for old in camera.get('moveClips', ()) if old['id'] == clip['id']), None)
    for channel, field in (('position', 'position'), ('target', 'target'), ('focalLength', 'fov')):
        keys = camera['channels'][channel]
        value = clip['startingPose'][field]
        baseline = keys[0]['value'] if keys else camera['pose'][field]
        equal = (lambda a, b: all(abs(a[axis]-b[axis]) <= 1e-6 for axis in ('x','y','z'))) if channel != 'focalLength' else (lambda a, b: abs(a-b) <= 1e-6)
        if equal(value, sample_channel(camera,channel,clip['start'])) or (old and equal(value, old['startingPose'][field])):
            continue
        # Lens keys are an independent channel: composing a positional recipe
        # never changes them. The wizard disables lens edits in this case.
        if channel == 'focalLength' and keys and any(not equal(key['value'], baseline) for key in keys):
            if not equal(value, sample_lens(camera, clip['start'])):
                return 'camera_move_lens_animation', clip['id']
            continue
        if any(not equal(key['value'], baseline) for key in keys):
            return 'camera_move_animation', clip['id']
        if not equal(value, baseline):
            changes[channel] = (field, value)
    for channel, (field, value) in changes.items():
        camera['pose'][field] = value
        for key in camera['channels'][channel]:
            key['value'] = value
        for key in camera.get('keyframes', ()):
            key['value'][field] = value
    return None


def path_length(clip):
    p=clip['parameters']
    if clip['presetId'] in ANGULAR | {'roll'}:
        return abs(p.get('angle',0))
    if clip['presetId'] in ORBITS:
        pose=clip['startingPose'];center=p['center']
        return hypot(pose['position']['x']-center['x'],pose['position']['z']-center['z'])*p['sweep']*pi/180
    return abs(p['distance'])


def maximum_duration(clip, amplitude):
    speed=amplitude/3;pose=clip['startingPose'];preset=clip['presetId']
    if speed <= 0:return float('inf')
    if preset=='push-in' or (preset=='dolly-zoom' and clip['parameters']['distance']>0):
        distance=hypot(*(pose['position'][axis]-pose['target'][axis] for axis in ('x','y','z')))
        lens_clearance=distance*tan(pose['fov']*pi/360)/tan(179*pi/360)+1e-6 if preset=='dolly-zoom' else 0
        return max(0,distance-max(.1,lens_clearance))/speed
    if preset in ORBITS:
        center=clip['parameters']['center']
        return hypot(pose['position']['x']-center['x'],pose['position']['z']-center['z'])*2*pi/speed
    if preset in ANGULAR | {'roll'}:return (89 if preset=='tilt' else 180)/(amplitude*10)
    return 10000/speed


def retime_camera_move(clip, edge, time, fps, snap=True, stage_duration=float('inf')):
    """Clamp temporal handles at zero and preserve uniform speed while stretching.

    A half-arc retains its complete 180-degree path, so stretching changes its
    speed within the 0.1–3 multiplier range instead.
    """
    def normalized(value):return floor(value*1_000_000_000+.5)/1_000_000_000 if isfinite(value*1_000_000_000) else value
    value=normalized(floor(time*fps+.5)/fps if snap and isfinite(time*fps) else time)
    if not isfinite(value):return clip
    if edge=='move':return {**clip,'start':normalized(max(0,min(stage_duration-clip['duration'],value)))}
    amplitude=path_length(clip)/clip['duration']*(.1 if clip['presetId'] in ANGULAR | {'roll'} else 3)
    end=clip['start']+clip['duration']
    minimum=1/fps
    if clip['presetId']=='half-arc':minimum=max(minimum,path_length(clip))
    elif clip['presetId'] in ANGULAR:minimum=max(minimum,.1/(amplitude*10))
    elif clip['presetId'] in ORBITS:
        pose=clip['startingPose'];center=clip['parameters']['center']
        minimum=max(minimum,hypot(pose['position']['x']-center['x'],pose['position']['z']-center['z'])*pi/180*.1/(amplitude/3))
    elif clip['presetId']!='roll' and amplitude>0:minimum=max(minimum,.001/(amplitude/3))
    maximum=path_length(clip)*30 if clip['presetId']=='half-arc' else maximum_duration(clip,amplitude)
    duration=max(minimum,min(maximum,end-max(0,min(end-minimum,value)) if edge=='left' else min(stage_duration,value)-clip['start']))
    result={**clip,'start':normalized(max(0,end-duration)) if edge=='left' else clip['start'],'duration':normalized(duration),'parameters':{**clip['parameters']}}
    if clip['presetId']!='half-arc':
        ratio=result['duration']/clip['duration']
        key='angle' if clip['presetId'] in ANGULAR | {'roll'} else 'sweep' if clip['presetId'] in ORBITS else 'distance'
        result['parameters'][key]*=ratio
    return result


def roll_bank(clip, progress):
    return clip['startingPose'].get('roll', 0)+clip['parameters']['angle']*pi/180*max(0,min(1,progress))


def effective_pose(camera,time):
    pose={**camera['pose'],'position':sample_channel(camera,'position',time),'target':sample_channel(camera,'target',time),'fov':sample_lens(camera,time)}
    clips=sorted((c for c in camera.get('moveClips',()) if c['start']<=time),key=lambda c:c['start'],reverse=True)
    for channel in ('position','target'):
        owner=next((c for c in clips if channel in controlled_channels(c) and time < manual_resume_time(camera,c,channel)),None)
        if owner:
            # Endpoint functions are linear-progress samplers with the same captured geometry.
            p=max(0,min(1,(time-owner['start'])/owner['duration']))
            opening=owner['startingPose'];end=endpoint(owner)
            if owner['presetId']=='dolly-zoom':pose[channel]=dolly_pose(owner,p)[channel]
            elif owner['presetId'] in ANGULAR:
                a,b,c,angle,_,_=angular_basis(owner)
                pose[channel]={axis:pose['position'][axis]+a[i]*cos(angle*p)+b[i]*sin(angle*p)+c[i] for i,axis in enumerate(('x','y','z'))}
            elif owner['presetId'] in ORBITS:
                center=owner['parameters']['center'];angle=owner['parameters']['sweep']*pi/180*p*(1 if owner['parameters']['orbitDirection']=='clockwise' else -1)
                v=opening[channel]
                pose[channel]=dict(x=center['x']+(v['x']-center['x'])*cos(angle)+(v['z']-center['z'])*sin(angle),y=v['y'],z=center['z']-(v['x']-center['x'])*sin(angle)+(v['z']-center['z'])*cos(angle))
            else:pose[channel]={a:opening[channel][a]+(end[channel][a]-opening[channel][a])*p for a in ('x','y','z')}
    lens_owner=next((c for c in clips if 'focalLength' in controlled_channels(c) and time < manual_resume_time(camera,c,'focalLength')),None)
    if lens_owner:pose['fov']=dolly_pose(lens_owner,max(0,min(1,(time-lens_owner['start'])/lens_owner['duration'])))['fov']
    bank_owner=next((c for c in clips if 'roll' in controlled_channels(c) and time < manual_resume_time(camera,c,'roll')),None)
    pose['roll']=roll_bank(bank_owner,max(0,min(1,(time-bank_owner['start'])/bank_owner['duration']))) if bank_owner else sample_channel(camera,'roll',time)
    return pose


def effective_roll(camera,time,exclude=None):
    owner=next((c for c in sorted(camera.get('moveClips',()),key=lambda c:c['start'],reverse=True) if c['start']<=time and c['id']!=exclude and 'roll' in controlled_channels(c) and time < manual_resume_time(camera,c,'roll')),None)
    return roll_bank(owner,max(0,min(1,(time-owner['start'])/owner['duration']))) if owner else sample_channel(camera,'roll',time)


def dolly_pose(clip,progress):
    pose=clip['startingPose'];a=clip['parameters']['anchor']
    depth=hypot(*(a[k]-pose['position'][k] for k in ('x','y','z')))
    travel=clip['parameters']['distance']*max(0,min(1,progress));ratio=(depth-travel)/depth
    return {**pose,'position':{k:pose['position'][k]+(a[k]-pose['position'][k])*(travel/depth) for k in ('x','y','z')},'target':dict(a),'fov':2*atan(tan(pose['fov']*pi/360)/ratio)*180/pi}


def valid_dolly_geometry(clip):
    # Constant optical axis, linear depth and monotone FOV: endpoints bound the
    # complete eased interval, including holds. Never evaluate a singular ratio.
    p=clip['startingPose'];a=clip['parameters'].get('anchor')
    if not a or not all(isfinite(v) for v in a.values()) or not 1<=p['fov']<=179:return False
    if any(abs(a[k]-p['target'][k])>1e-6 for k in ('x','y','z')):return False
    depth=hypot(*(a[k]-p['position'][k] for k in ('x','y','z')));remaining=depth-clip['parameters']['distance']
    scale=max(1,*(abs(v) for point in (a,p['position']) for v in point.values()))
    if not all(isfinite(v) for v in (depth,remaining)) or min(depth,remaining)<=1e-6+64*2.220446049250313e-16*scale or abs(clip['parameters']['distance'])<=64*2.220446049250313e-16*(scale+abs(clip['parameters']['distance'])):return False
    end=dolly_pose(clip,1)
    return all(isfinite(v) for v in end['position'].values()) and isfinite(end['fov']) and 1<=end['fov']<=179


def safe_dolly_orientation(clip):
    p=clip['startingPose'];f=[p['target'][k]-p['position'][k] for k in ('x','y','z')];length=hypot(*f);f=[v/length for v in f]
    return max(abs(f[0]), abs(f[2])) > 1e-6


def finite_vector_interpolation(camera):
    """Finite key values can still overflow the shared right-left interpolation.

    Check all sampled vector channels once, before recipe-specific proofs.
    """
    return (all(isfinite(right['value'][axis]-left['value'][axis]) for channel in ('position','target') for left,right in zip(camera['channels'][channel],camera['channels'][channel][1:]) for axis in ('x','y','z'))
            and all(isfinite(right['value']-left['value']) for left,right in zip(camera['channels']['roll'],camera['channels']['roll'][1:])))


def values_equal(channel, left, right, tolerance=1e-6):
    return abs(left-right)<=tolerance if channel in {'focalLength','roll'} else all(abs(left[a]-right[a])<=tolerance for a in ('x','y','z'))


# Per-component world metres, vertical FOV degrees, normalized-up components.
# Renderer fixture and scope: docs/guides/camera-moves.md.
SEAM_TOLERANCE = 1e-6


def manual_resume_time(camera, clip, channel):
    keys = camera['channels'][channel]
    explicit = next((k['time'] for k in keys if k['time'] >= clip['start'] + clip['duration'] and k.get('manualBoundary')), float('inf'))
    return min(explicit, next((left['time'] for left, right in zip(keys, keys[1:])
                 if left['time'] >= clip['start'] + clip['duration']
                 and left['value']!=right['value']), float('inf')))


def _manual_anchor_values(camera, clip, channel, resume):
    """Compare the recipe hold with an unmarked manual resumption.

    Callers supply their actual candidate camera: stored admission/disclosure
    retain its recipes; replacement impact first substitutes the proposed one.
    Primitive validation remains the caller's prerequisite.
    """
    if (not isfinite(resume)
            or any(k['time'] == resume and k.get('manualBoundary') for k in camera['channels'][channel])
            or any(c['start'] > clip['start'] and c['start'] <= resume
                   and channel in controlled_channels(c) for c in camera.get('moveClips', ()))):
        return None
    held_camera = {**camera, 'channels': {**camera['channels'], channel: []}}
    held = effective_roll(held_camera, resume) if channel == 'roll' else effective_pose(held_camera, resume)['fov' if channel == 'focalLength' else channel]
    return held, sample_channel(camera, channel, resume)


def seam_details(camera):
    """Disclose stored start joins, including relative sightlines and manual anchors."""
    details = []
    clips = sorted(camera.get('moveClips', ()), key=lambda c: c['start'])
    if any(primitive_issue(c) for c in clips): return []
    for index, clip in enumerate(clips):
        channels = controlled_channels(clip)
        before = {**camera, 'moveClips': [c for c in clips if c['start'] < clip['start']]}
        pose = effective_pose(before, clip['start'])
        aligned = {**clip, 'startingPose': {**clip['startingPose']}, 'parameters': {**clip['parameters']}}
        for channel in channels:
            field = 'fov' if channel == 'focalLength' else channel
            actual = clip['startingPose'][field]
            expected = pose[field]
            if channel == 'target' and relative_angular_join(clip, index > 0):
                expected = {a: clip['startingPose']['position'][a] + pose['target'][a] - pose['position'][a] for a in ('x','y','z')}
            if not values_equal(channel, actual, expected):
                details.append(dict(clipId=clip['id'], time=clip['start'], channel=channel,
                                    kind='starting_composition', actual=actual, expected=expected, tolerance=SEAM_TOLERANCE))
            aligned['startingPose'][field] = expected
        if clip['presetId'] == 'dolly-zoom':
            aligned['parameters']['anchor'] = aligned['startingPose']['target']
        for channel in channels:
            resume = manual_resume_time(camera, clip, channel)
            anchor = _manual_anchor_values(camera, clip, channel, resume)
            if anchor is None:
                continue
            expected, actual = anchor
            if not values_equal(channel, actual, expected):
                details.append(dict(clipId=clip['id'],time=resume,channel=channel,kind='manual_anchor',actual=actual,expected=expected,tolerance=SEAM_TOLERANCE,alignedClip=None))
        # Only this recipe is offered. Neighbors and manual curves are never rewritten.
        for detail in details:
            if detail['clipId'] == clip['id'] and detail['kind']=='starting_composition': detail['alignedClip'] = aligned
    return details


def animation_impact(camera, clip, duration):
    """Disclose complete interpolation segments and the move's endpoint hold.

    Channel ranges describe the replaced keys. The overall preview range
    also covers an incoming segment whose spatial tangent can change.
    """
    channels=[]; start=clip['start']; reasons=set(); ranges={}
    primitive_valid = None
    candidate_camera = None
    for channel in controlled_channels(clip):
        keys=camera['channels'][channel]
        anchor=None
        resume = manual_resume_time(camera, clip, channel)
        mismatch = False
        if isfinite(resume) and not any(k['time']==resume and k.get('manualBoundary') for k in camera['channels'][channel]):
            # Keep primitive checking lazy, before inspecting neighboring recipes.
            # The candidate and camera do not change during this impact query.
            if primitive_valid is None:
                primitive_valid = primitive_issue(clip) is None
            if primitive_valid:
                if candidate_camera is None:
                    candidate_camera = {**camera, 'moveClips': [c for c in camera.get('moveClips', ()) if c['id'] != clip['id']] + [clip]}
                anchor_values = _manual_anchor_values(candidate_camera, clip, channel, resume)
                if anchor_values is not None:
                    mismatch = not values_equal(channel, anchor_values[0], anchor_values[1])
        affected=[(left,right) for left,right in zip(keys,keys[1:])
                  if not right.get('holdIncoming') and right['time']>clip['start'] and left['time']<duration
                  and (left['time']<clip['start']+clip['duration'] or mismatch and left['time']>=resume)
                  and left['value']!=right['value']]
        if affected:
            channels.append(channel)
            boundary=max(0,min(clip['start'],*(left['time'] for left,right in affected)))
            desired=clip['startingPose']['fov' if channel=='focalLength' else channel]
            if boundary==clip['start'] and desired!=sample_channel(camera,channel,clip['start']):
                earlier=[key['time'] for key in keys if key['time']<clip['start']]
                boundary=min(boundary,earlier[-1]) if earlier else 0
            ranges[channel]=dict(start=boundary,end=duration)
            start=min(start,boundary)
            if channel in {'position', 'target'}:
                start = min(start, spatial_impact_start(keys, boundary, clip['start'], desired))
            reasons.update(('interpolation','boundary_anchor','endpoint_hold'))
    return dict(cameraId=camera['id'],cameraName=camera['name'],channels=channels,channelRanges=ranges,affectedRange=dict(start=max(0,start),end=duration),reasons=sorted(reasons))


def replacement_basis(camera, clip, duration, composition):
    from hashlib import sha256
    import json
    impact=animation_impact(camera,clip,duration)
    if impact['channels'] and composition:
        # Explicit opening-composition edits can also affect static pre-roll.
        impact['affectedRange']['start']=0
        impact['reasons'].append('starting_composition')
        for channel,field in (('position','position'),('target','target'),('focalLength','fov'),('roll','roll')):
            if not values_equal(channel,sample_channel(camera,channel,clip['start']),clip['startingPose'][field]) and channel not in impact['channels']:
                keys=camera['channels'][channel]
                if not any(not values_equal(channel,k['value'],keys[0]['value']) for k in keys):
                    impact['channels'].append(channel)
        impact['channelRanges']={ch:dict(start=0,end=duration) for ch in impact['channels']}
    basis=sha256(json.dumps(dict(camera=camera,clip=clip,duration=duration,composition=composition,impact=impact),sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    return impact,basis


def replace_animation(camera, clip, impact):
    """Remove only disclosed suffixes; preserve the left boundary and earlier keys.

    A new manual anchor at move start records the captured composition. Deleting
    the recipe later exposes this baseline, never the replaced historical curve.
    """
    from copy import deepcopy
    from uuid import uuid5, NAMESPACE_URL
    def anchor_id(channel,boundary=False):
        return str(uuid5(NAMESPACE_URL,f"camera-move-replacement/{clip['id']}/{channel}/{boundary}"))
    for channel in impact['channels']:
        boundary=impact['channelRanges'][channel]['start']
        keys=[deepcopy(k) for k in camera['channels'][channel] if k['time']<=boundary]
        value=clip['startingPose']['fov' if channel=='focalLength' else channel]
        if not keys or keys[-1]['time']<boundary:
            keys.append(dict(id=anchor_id(channel,True),time=boundary,value=deepcopy(sample_channel(camera,channel,boundary))))
        if keys and keys[-1]['time']==clip['start']:
            keys[-1]['value']=deepcopy(value)
        else:
            keys.append(dict(id=anchor_id(channel),time=clip['start'],value=deepcopy(value)))
        camera['channels'][channel]=keys
    # Legacy aggregate frames are projections and must not resurrect erased keys.
    if impact['channels']:
        camera['keyframes']=[]


def validate_replacement_transition(before, after, approved):
    old_cameras={c['id']:c for c in before['data']['cameras']}
    for camera in after['data']['cameras']:
        old=old_cameras.get(camera['id'])
        if old is None: continue
        old_clips={c['id']:c for c in old.get('moveClips',())}
        for clip in camera.get('moveClips',()):
            proof=approved.get((str(after['id']),camera['id'],clip['id']))
            if proof:
                if clip!=proof['clip'] or any(camera['channels'][ch]!=keys for ch,keys in proof['channels'].items()):
                    raise ContractError('camera_move_review_stale',CAMERA_MOVE_MESSAGES['camera_move_review_stale'][0],UUID(str(after['id'])))
                continue
            if old_clips.get(clip['id'])==clip:continue
            impact=animation_impact(old,clip,before['data']['duration'])
            if impact['channels'] and any(old['channels'][ch]!=camera['channels'][ch] for ch in impact['channels']):
                raise ContractError('camera_move_review_required',CAMERA_MOVE_MESSAGES['camera_move_review_required'][0],UUID(str(after['id'])))


def convert_camera_move(camera, identity, duration):
    """Bake effective owned channels, including their holds, into ordinary keys.

    No sampled shadow or recipe survives. Explicit boundary keys release older
    holds without interpolating a bridge through the preceding manual segment.
    Quarter-point adaptive refinement bounds curved/eased interpolation error;
    a 30 Hz seed prevents missing complete turns and moving-axis roll changes.
    """
    from copy import deepcopy
    from uuid import uuid4
    clip = next((c for c in camera.get('moveClips', ()) if c['id'] == identity), None)
    if clip is None:
        raise ContractError('missing_object', '运镜不存在。')
    original = deepcopy(camera)
    converted = {}
    for channel in controlled_channels(clip):
        start = clip['start']
        following = [c['start'] for c in original.get('moveClips', ()) if c['start'] > start and channel in controlled_channels(c)]
        end = min(duration, manual_resume_time(original, clip, channel), *following)
        def value(time):
            return deepcopy(effective_pose(original,time)['fov' if channel == 'focalLength' else channel])
        def error(actual, mixed):
            if channel in {'focalLength', 'roll'}:
                return abs(actual-mixed)
            return max(abs(actual[a]-mixed[a]) for a in ('x','y','z'))
        tolerance=1e-5
        samples={start:value(start),end:value(end)}
        times={start,end, min(end,start+clip['duration'])}
        times.update(k['time'] for keys in original['channels'].values() for k in keys if start<k['time']<end)
        times.update(t for c in original.get('moveClips',()) for t in (c['start'],c['start']+c['duration']) if start<t<end)
        # Seeds are bounded independently of scene duration; long static holds
        # need no dense keys. Dynamic roll can still depend on later view motion.
        for left,right in zip(sorted(times),sorted(times)[1:]):
            count=max(1,int(min(239,(right-left)*30))+1)
            for i in range(count):samples[left+(right-left)*(i/count)]=value(left+(right-left)*(i/count))
        samples.update({t:value(t) for t in times})
        keys=[deepcopy(k) for k in original['channels'][channel] if k['time']<start or k['time']>end]
        # Preserve first-key backward extrapolation when the recipe was the
        # first authored channel input; zero is an ordinary baseline anchor.
        if start>0 and not any(k['time']<start for k in keys):
            keys.append(dict(id=str(uuid4()),time=0,value=deepcopy(sample_channel(original,channel,0))))
        probes = {}
        for depth in range(23):
            if len(samples) > 100000:
                raise ContractError('camera_move_conversion_precision', CAMERA_MOVE_MESSAGES['camera_move_conversion_precision'][0])
            path = sorted(keys + [dict(time=t, value=v, manualBoundary=t in (start, end)) for t, v in samples.items()], key=itemgetter('time'))
            splits = {}
            for i, (a, b) in enumerate(zip(path, path[1:])):
                left, right = a['time'], b['time']
                if left < start or right > end:
                    continue
                for fraction in (.25, .5, .75):
                    at = left+(right-left)*fraction
                    if at not in probes:
                        probes[at] = value(at)
                    chord = {k: a["value"][k]+(b["value"][k]-a["value"][k])*fraction for k in ("x","y","z")} if channel in {"position", "target"} else None
                    if ((chord and error(probes[at], chord) > tolerance) or
                            error(probes[at], interpolate(channel, path, i, fraction)) > tolerance):
                        mid = left+(right-left)*.5
                        splits[mid] = value(mid)
                        break
            if not splits:
                break
            samples.update(splits)
        else:
            raise ContractError('camera_move_conversion_precision', CAMERA_MOVE_MESSAGES['camera_move_conversion_precision'][0])
        for time,v in sorted(samples.items()):
            existing=next((k for k in original['channels'][channel] if k['time']==time),None)
            key=dict(id=existing['id'] if existing else str(uuid4()),time=time,value=v)
            if time==start:
                key['manualBoundary']=True
                if not values_equal(channel,v,sample_channel(original,channel,start),tolerance=1e-12):key['holdIncoming']=True
                elif existing and existing.get('holdIncoming'):key['holdIncoming']=True
            if time == end:
                key['manualBoundary'] = True
            if time==end and existing:
                key.update({k:deepcopy(v) for k,v in existing.items() if k in {'transition'}})
            keys.append(key)
        converted[channel]=sorted(keys,key=lambda k:k['time'])
    camera['channels'].update(converted)
    camera['moveClips']=[c for c in camera['moveClips'] if c['id']!=identity]
