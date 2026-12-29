"""FP64 reference for the finite open pool in validate_gpu_water_horizon_shadow.

Pass classify() the result of capture(...), including real wave normals if enabled.
The ideal mirror hits room geometry. W1 is the first depth slab on the biased
screen ray, before coverage checks. Neither trace uses the shader's final colour,
the shadow map or the other trace's answer. Only forward-going TIR probes in
the 192 x 128, 90-degree, pitch-only fixture with 64 or 128 trace steps are supported.
"""
import math


W, H = 192, 128
NEAR, FAR = .05, 128.
TOP = 8. / 9.


def _dot(a, b):
    return sum(i*j for i, j in zip(a, b))


def _unit(vector):
    length = math.hypot(*vector)
    return tuple(i/length for i in vector)


def _at(p, d, t):
    return tuple(i + j*t for i, j in zip(p, d))


def _project(p):
    return (W/2 - H/2*p[0]/p[2], H/2 - H/2*p[1]/p[2])


def _distance(depth):
    return 1. / ((1.-depth)/NEAR + depth/FAR)


def _visible(pixel):
    return 0 <= pixel[0] < W and 0 <= pixel[1] < H


def _cells(a, b):
    """Sort grid crossings, then classify each open interval by its midpoint."""
    dx, dy = b[0]-a[0], b[1]-a[1]
    cuts = {0., 1.}
    for start, end in zip(a, b):
        for edge in range(math.floor(min(start, end))+1, math.ceil(max(start, end))):
            cuts.add((edge-start)/(end-start))
    cuts = sorted(cuts)
    for lo, hi in zip(cuts, cuts[1:]):
        mid = .5*(lo+hi)
        yield (math.floor(a[0]+mid*dx), math.floor(a[1]+mid*dy)), lo, hi


def _screen_hit(scene, origin, direction, steps):
    """Intersect the ray with centre-sampled W1 slabs in increasing travel order."""
    fields = scene['textures']
    if direction[2] >= -1e-6 or origin[2] >= -NEAR-.0001:
        return None, 'unsupported or clipped ray'
    start = _project(origin)
    first, last = _at(origin, direction, .05), _at(origin, direction, 64.)
    a, b = _project(first), _project(last)
    if not _visible(start) or not _visible(a):
        return None, 'offscreen origin'
    span = max(abs(i-j) for i, j in zip(a, b))
    source = tuple(map(math.floor, start))
    base = None

    # Pixel boundaries are affine on the screen, not in metres.
    def travel(u):
        left, right = (1.-u)/-first[2], u/-last[2]
        return (.05*left+64.*right)/(left+right)

    for cell, lo, hi in _cells(a, b):
        if (hi-lo)*span <= .0001:
            continue
        if not _visible(cell):
            break
        if base is None:
            base = cell
        if max(abs(i-j) for i, j in zip(cell, base)) >= steps-1:
            return None, 'zero confidence or step limit'
        x, y = cell
        d = fields['depthtex1'][y][x][0]
        if not 0. <= d <= 1.:
            return None, 'invalid opaque depth'
        t0, t1 = travel(lo), travel(hi)
        z0, z1 = (-origin[2]-t*direction[2] for t in (t0, t1))
        opaque = _distance(d)
        if fields['colortex5'][y][x][3] == 0.:
            if d < 1. and opaque <= z1:
                return None, 'unknown blocker'
            continue
        if fields['colortex6'][y][x][0] != d or d == 1. or fields['colortex5'][y][x][3] != 1.:
            return None, 'unmatched W1'
        thickness = min(.5, max(.15, z1-z0))
        if cell == source or opaque > z1 or opaque+thickness < z0:
            continue
        entry = max(t0, (opaque+origin[2])/-direction[2])
        leave = min(t1, (opaque+thickness+origin[2])/-direction[2])
        if leave < entry:
            continue
        # Negative traversal can land exactly on the cell's excluded edge.
        for fraction in (0., .001, .5005):
            hit = _at(origin, direction, entry+(leave-entry)*fraction)
            if tuple(map(math.floor, _project(hit))) == cell:
                return (cell, hit), None
        return None, 'ambiguous W1 edge'
    return None, 'no W1 hit'


def _margin(xz):
    x, z = xz
    return min(6.-abs(x), z+10., 5.-z)


def classify(scene, x, y, steps=64):
    """Return world XZ and bottom-up screen positions, with no colour inference.

    kind describes the unbiased room hit. w1_kind identifies the sampled surface.
    last_row lists the top footprint's final row of pixels in traversal order.
    missing is its subset with neither a water record nor an owner. Check reliable
    before using geometry as a regression oracle. It does not certify visibility.
    """
    if steps not in (64,128):
        raise ValueError('Expected a supported screen trace budget')
    if (scene['width'], scene['height']) != (W, H) or not _visible((x, y)):
        raise ValueError('Expected a pixel of the 192 x 128 pool')
    result = dict(kind='miss', physical_xz=None, physical_inside=None,
                  w1_kind='miss', w1_xz=None, w1_inside=None, w1_pixel=None,
                  w1_screen=None, plane_screen=None, last_row=[], missing=[],
                  reliable=False, reason='no usable exit')
    fields = scene['textures']
    record, owner = (fields[name][y][x] for name in ('colortex7', 'colortex8'))
    if not (abs(owner[0]*255.-1.) <= .002 and abs(owner[3]*255.-1.) <= .002
            and 0. <= record[3] < 1. and abs(record[3]-fields['depthtex0'][y][x][0]) <= 1./16777215.
            and abs(_dot(record[:3], record[:3])-1.) <= .001):
        return result
    eye = scene['eye']
    up = _unit(scene['up'])
    incident = scene['rays'][y][x]
    normal = _unit(record[:3])
    cosine = _dot(incident, normal)
    rise = _dot(incident, up)
    if rise <= .03 or cosine <= 0. or _dot(normal, up) < .65 or 1.333**2*(1.-cosine*cosine) <= 1.:
        result['reason'] = 'not a visible internal reflection'
        return result
    direction = _at(incident, normal, -2.*cosine)
    world_z = (0., -up[2], up[1])

    def world_xz(point):
        return eye[0]+point[0], eye[2]+_dot(point, world_z)

    # The room extends beyond the finite patch of water. A reflected floor
    # coordinate outside this patch does not establish a continuous water path.
    launch = tuple(i*(TOP-eye[1])/rise for i in incident)
    sx, sz = world_xz(launch)
    dx, dy, dz = direction[0], _dot(direction, up), _dot(direction, world_z)
    if dy >= 0. or dz >= 0. or _margin((sx, sz)) <= 0.:
        result['reason'] = 'outside forward pool model'
        return result
    floor = -3./dy
    wall = min((-14.-sz)/dz, (math.copysign(9., dx)-sx)/dx if dx else math.inf)
    physical = world_xz(_at(launch, direction, min(floor, wall)))
    result.update(kind='floor' if floor < wall else 'wall', physical_xz=physical,
                  physical_inside=_margin(physical) > 0.)

    # W1 uses the actual front attachment, including its depth quantisation.
    axial = _distance(record[3])
    start = tuple(i*axial/-incident[2] for i in incident)
    bias = .01
    if up[2] < 0. and axial+bias*up[2] <= NEAR+.0001:
        bias = max(0., (axial-NEAR-.000101)/-up[2])
    candidate, reason = _screen_hit(scene, _at(start, up, -bias), direction, steps)
    if not candidate:
        result['reason'] = reason
        return result
    (i, j), hit = candidate
    measured = world_xz(hit)
    cap = _at(hit, up, _dot(start, up)-_dot(hit, up))
    result.update(w1_kind=scene['classes'][j][i], w1_xz=measured, w1_inside=_margin(measured) > 0.,
                  w1_pixel=(i, j), w1_screen=_project(hit))
    if cap[2] >= -1e-6:
        result['reason'] = 'behind camera'
        return result
    endpoint = result['plane_screen'] = _project(cap)
    if not _visible(endpoint):
        result['reason'] = 'offscreen footprint'
        return result
    path = [cell for cell, lo, hi in _cells((x+.5, y+.5), endpoint) if hi-lo > 1e-12]
    last = [cell for cell in path if cell[1] == math.floor(endpoint[1])]
    missing = [(u, v) for u, v in last if not any(fields['colortex7'][v][u])
               and not any(fields['colortex8'][v][u])]
    result.update(last_row=last, missing=missing)
    if result['kind'] != result['w1_kind'] or result['physical_inside'] != result['w1_inside']:
        result['reason'] = 'room and W1 disagree'
    elif not last or len(path) > 128 or min(abs(_margin(q)) for q in (physical, measured)) < .001:
        result['reason'] = 'ambiguous extent or path limit'
    else:
        result.update(reliable=True, reason=None)
    return result
