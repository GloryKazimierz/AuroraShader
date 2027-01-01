"""Independent screen coverage of horizontal terraces in bed_fixture.

These zero-roll cameras see a straight joint across the image. Project the
known world edge instead of fitting a line to GPU depths. A nearby occluding
shelf hides the joint, so its silhouette lies between sampled row centres.
"""
import math


def rim_support(scene, x, y, expected):
    """Return the expected multiplier on an already accepted planar hit."""
    _, row = expected['pixel']
    centre = row + .5
    delta = expected['screen'][1] - centre
    side = -1 if delta < 0 else 1
    # The tile and its one-pixel halo cover rows [lo, hi]. No X variation
    # exists on these terraces. Only a Y support search can leave the face.
    origin = (row//8)*8
    lo, hi = origin-1, origin+8
    if all(lo <= i <= hi for i in (row-2*side, row+3*side)):
        return 1.

    step, shallow, deep = scene['bed']
    near = scene['near_shelf']
    shelf = expected['face'] == 'shelf'
    height = -sum(a*b for a,b in zip(scene['front'][y][x],scene['up']))
    drop = height + (shallow if near or shelf else deep)
    c,s = scene['model'][1][1:3]
    edge = .5*scene['height']*(1. + scene['projection'][5]*(s*step-c*drop)/(c*step+s*drop))
    if near:
        edge = math.floor(edge+.5)

    # A three-row centre needs a full texel between its centre and the
    # edge. Two texels give full support. Retain the joint's 1% endpoint
    # margin when it lies strictly between two samples.
    def fraction(at):
        distance = at-edge if shelf!=near else edge-at
        if distance <= 1.:
            return 0.
        if distance >= 2.:
            return 1.
        return max(.01,min(.99,distance-1.))

    f = abs(delta)
    a,b = fraction(centre),fraction(centre+side)
    if near:
        return math.sqrt((1.-f)*a+f*b)
    return min(1.,a+f*b/(1.-f))


def check_planar_hit(scene, x, y, expected, before, actual):
    """Check every prior hit, returning its predicted confidence multiplier."""
    if (not expected['supported'] or expected['face']=='wall'
            or tuple(before[:2])!=expected['pixel'] or before[:3]!=actual[:3]
            or not 0. < actual[3] <= before[3] <= 1.):
        raise AssertionError(f'Invalid planar receiver at {(x,y)}')
    scale = rim_support(scene,x,y,expected)
    if scale==1.:
        valid = before==actual
    else:
        # Compare the ratio, so even a low incoming weight is constrained.
        valid = actual[3]<before[3] and abs(actual[3]/before[3]-scale)<.003
    if not valid:
        raise AssertionError(f'Planar support at {(x,y)} expected {scale} times {before}, got {actual}')
    return scale
