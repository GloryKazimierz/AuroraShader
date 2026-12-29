"""Independent FP64 reach estimates for a narrow crop of the flat pool.

The camera is 17 mm below the top at world XZ (0, 4), looking up 20 degrees.
The 64-pixel width keeps the same focal length as a full-height 90° view.
Report required work even when the shader would have stopped at a budget.
"""
import json
import math


HEIGHTS = (128, 256, 384, 512, 720, 1080)
WIDTH = 64
IMMERSION = .017
DEPTH = 3.
S, C = math.sin(math.radians(20)), math.cos(math.radians(20))


def _budget_weight(steps, limit):
    # The last quarter of the reach already loses reflection confidence.
    t = min(1., max(0., (steps-.75*limit)/(.25*limit)))
    return 1. - t*t*(3.-2.*t)


def reach(height):
    """Return bottom-up screen positions and two separate grid-walk costs.

    ideal_floor_xz is the unbiased mirror intersection. The traced ray starts
    below the interface, intersects the biased floor, and reads W1 at that
    pixel's centre. hit_screen uses the W1 axial depth, not the exact floor.
    This is an analytic, unquantised reference for these single-column probes.
    """
    if not isinstance(height, int) or height <= 0:
        raise ValueError('Expected a positive integer viewport height')
    f = height / 2.
    x, y = WIDTH//2, math.floor(60.5/128*height)
    u, v = (x+.5-WIDTH/2)/f, (y+.5-f)/f
    # World ray per metre of incident camera depth: (u, rise, -forward).
    # Reflection in a horizontal plane reverses only the vertical component.
    rise, forward = S+C*v, C-S*v
    length = math.hypot(u, v, 1.)
    if rise <= 0. or 1.333**2*(1.-(rise/length)**2) <= 1.:
        raise ValueError('Expected a visible top and total internal reflection')
    z = IMMERSION/rise
    bias = .01
    if z-S*bias <= .0501:
        bias = max(0., (z-.050101)/S)

    def xz(t):
        return u*(z+t), 4.-forward*(z+t)

    def project(t, cap=False):
        # Relative to the eye, before rotation into view space.
        up = IMMERSION if cap else IMMERSION-bias-rise*t
        along = forward*(z+t)
        axial = C*along+S*up
        return WIDTH/2 + f*u*(z+t)/axial, f + f*(C*up-S*along)/axial

    first = project(.05/length)
    floor_t = (DEPTH-bias)/rise
    floor_screen = project(floor_t)
    row = math.floor(floor_screen[1])
    center_slope = (row+.5-f)/f
    # In this column each higher pixel sees a farther floor or the far wall.
    # A W1 intersection inside this very cell is therefore the first hit.
    sample_depth = (IMMERSION-DEPTH)/(S+C*center_slope)
    hit_t = (sample_depth-(z-S*bias))/(1.-2.*S*rise)
    hit = project(hit_t)
    cap = project(hit_t, cap=True)
    if not (0.05 < hit_t*length < 64. and math.floor(hit[1]) == row
            and 0. < hit[1] < first[1] < height and 0. < cap[1] < y+.5
            and all(math.floor(p[0]) == x for p in (first, floor_screen, hit, cap))
            and xz(hit_t)[1] > -10. and (C-S*center_slope)*sample_depth < 18.):
        raise ValueError('Probe requires a general screen-space traversal')

    # Both walks are monotone within one column. The trace starts 5 cm
    # down the reflected ray. The footprint starts at the actual water pixel.
    steps = math.floor(first[1])-row+1
    cells = y-math.floor(cap[1])+1
    return dict(width=WIDTH, height=height, x=x, y=y,
                ideal_floor_xz=xz(DEPTH/rise), biased_floor_xz=xz(floor_t),
                biased_floor_screen=floor_screen, first_screen=first,
                w1_xz=xz(hit_t), hit_screen=hit, cap_screen=cap,
                trace_steps=steps, footprint_cells=cells,
                trace_weight_64=_budget_weight(steps, 64),
                trace_weight_128=_budget_weight(steps, 128))


if __name__ == '__main__':
    print(json.dumps([reach(h) for h in HEIGHTS], indent=2, allow_nan=False))
