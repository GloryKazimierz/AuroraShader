"""Local underwater exit and interpolation regressions for real composite1.

The camera looks straight up through a finite pool at a flat opaque ceiling.
All inputs are synthetic. The caller selects the shader revision before running.
"""
import math


def exit_tests(runner, baseline=False):
    from validate_gpu import compare, require
    from validate_gpu_water_transport import analytical_transport, render_resolve
    from validate_gpu_water_underwater import finite_pool_scene

    options = dict(WATER_UNDERWATER=1, WATER_SCREEN_REFLECTIONS=1,
                   WATER_REFLECTION_STRENGTH=0.0, WATER_TRACE_TILES=0,
                   WATER_REFLECTION_STEPS=128, WATER_REFRACTION=0, WATER_FOAM=0,
                   WATER_BODY=0, WATER_CLARITY=1.0)
    scene = finite_pool_scene(96, 64, pitch=-90.)
    textures = scene["textures"]
    native = textures["colortex0"]
    eta = 1.333
    comparisons = []

    # Snell's law, in camera coordinates. The surface and ceiling lie one
    # and five metres from the eye. The air leg starts 1 cm above the water.
    def ceiling_projection(x, y):
        a, b = (x + .5 - 48) / 32, (y + .5 - 32) / 32
        slope = eta / math.sqrt(1 + (1 - eta**2) * (a*a + b*b))
        scale = 32 * (1 + 3.99 * slope) / 5
        return 48 + a * scale, 32 + b * scale

    def expected(point, rgb):
        x, y = point
        metres = math.dist(scene["front"][y][x], (0., 0., 0.))
        result = analytical_transport(tuple(c * eta**2 for c in rgb),
                                      0., metres, 0., 0., 1., (0., 0., 0.))
        return result + (native[y][x][3],)

    # Four disjoint copies of one ray. Each noncentral tap adds a distinct
    # channel. Thus a partial reweight cannot pass the nearest-color test.
    colors = ((.125, .25, .5), (1., .25, .5), (.125, 1., .5), (.125, .25, 1.5))
    sources = ((59, 45), (36, 45), (59, 18), (36, 18))
    taps, filtered, nearest = [], [], []
    for source in sources:
        u, v = ceiling_projection(*source)
        x, y = math.floor(u), math.floor(v)
        dx, dy = u - x - .5, v - y - .5
        sx, sy = (-1 if dx < 0 else 1), (-1 if dy < 0 else 1)
        fx, fy = abs(dx), abs(dy)
        weights = ((1-fx)*(1-fy), fx*(1-fy), (1-fx)*fy, fx*fy)
        require(min(weights) > .05, "Exit fixture lost one of its active taps")
        footprint = ((x, y), (x+sx, y), (x, y+sy), (x+sx, y+sy))
        taps.append(footprint)
        for (i, j), rgb in zip(footprint, colors):
            require(scene["classes"][j][i] == "ceiling" and scene["front"][j][i] is not None,
                    "Exit fixture lacks a paired ceiling sample")
            textures["colortex5"][j][i] = rgb + (1.,)
        mixed = tuple(sum(w * c[k] for w, c in zip(weights, colors)) for k in range(3))
        filtered.append(expected(source, mixed))
        nearest.append(expected(source, colors[0]))
    require(len({p for group in taps for p in group}) == 16, "Overlapping exit controls")

    def render(label, edits=()):
        # Each negative control starts from the same clean scene.
        inputs = dict(textures)
        for name, (x, y), value in edits:
            if inputs[name] is textures[name]:
                inputs[name] = [row[:] for row in textures[name]]
            inputs[name][y][x] = value
        image = render_resolve(runner, dict(scene, textures=inputs), options, label=label)
        require(all(actual[3] == original[3] for row, ref in zip(image, native)
                    for actual, original in zip(row, ref)), label + " changed alpha")
        return image

    def check(image, points, wanted, label, tolerance=0.):
        actual = [image[y][x] for x, y in points]
        comparisons.append(compare([actual], [wanted], label, absolute=tolerance))

    clean = render("Clean finite exits")
    # FP32 unprojection and depth-plane intersection perturb bilinear weights.
    check(clean, sources, filtered, "Clean Snell interpolation", 3e-4)

    axis = ((47, 31), (48, 31), (47, 32), (48, 32))
    axis_native = [native[y][x] for x, y in axis]
    for point in axis:
        require(tuple(map(math.floor, ceiling_projection(*point))) == point,
                "Near-axis ray escaped the source cell")
    axis_expected = [expected((x, y), textures["colortex5"][y][x][:3]) for x, y in axis]
    check(clean, axis, axis_native if baseline else axis_expected,
          "Four same-cell exits", 0. if baseline else 2e-5)

    # Only the destination is corrupted. The source's exit record stays valid.
    # The fourth destination has an explicit blocker, rejected even by 33c98ff.
    front = (.25, 0., 0., 1.)
    blocker = (1., 0., 0., 0.)
    zero = (0., 0., 0., 0.)
    bad = render("Local exit failures", (
        ("depthtex0", taps[0][0], front),
        ("colortex7", taps[1][0], zero),
        ("colortex8", taps[2][0], zero),
        ("colortex8", taps[3][0], blocker),
        ("depthtex1", axis[0], front),
        ("colortex9", axis[1], (-1., 0., 0., 1.)),
        ("colortex5", axis[2], zero),
        ("depthtex0", axis[3], front),
    ))
    target_native = [native[y][x] for x, y in sources]
    check(bad, sources[:3], filtered[:3] if baseline else target_native[:3],
          "Stale front, missing surface and unowned foreground", 3e-4 if baseline else 0.)
    check(bad, sources[3:], target_native[3:], "Explicit target blocker")
    check(bad, axis, axis_native, "Same-cell depth, share, color and front mismatches")

    # Block X, Y and diagonal independently. Leave one entire footprint valid.
    # The unaffected ray must still integrate all four colors in each render.
    for name, value in (("colortex8", blocker), ("depthtex0", front)):
        image = render("Local tap failures " + name,
                       [(name, taps[i][i+1], value) for i in range(3)])
        check(image, sources[:3], filtered[:3] if baseline else nearest[:3],
              "Blocked X/Y/diagonal " + name, 3e-4 if baseline else 2e-5)
        check(image, sources[3:], filtered[3:], "Untouched interpolation " + name, 3e-4)

    # A short metal cornice in this cell occludes a farther ceiling just
    # inside the next cell. DDA skips its origin, so a late fallback loses.
    edge = (50,32)
    def project(z):
        a,b = 2.5/32,.5/32
        k = eta/math.sqrt(1+(1-eta**2)*(a*a+b*b))
        return math.floor(48.+32*a*(1.+(z-1.01)*k)/z)

    require(project(1.5)==50 and project(5.)==51, "Cornice and ceiling must be distinct")
    depth = (.5+.5*((128.+.05)-2.*128.*.05/1.5)/(128.-.05),0.,0.,1.)
    edits = [('depthtex1',edge,depth), ('colortex6',edge,depth)]
    copper = (1.,.25,.0625)
    covered = render("Near cornice", edits+[('colortex5',edge,copper+(1.,))])
    missing = render("Unknown cornice", [edits[0],('colortex5',edge,zero),
                                          ('colortex6',edge,(1.,0.,0.,1.))])
    far_rgb = textures['colortex5'][32][51][:3]
    check(covered,[edge],[expected(edge,far_rgb if baseline else copper)],
          "Nearer cell wins", 3e-5)
    check(missing,[edge],[native[32][50]],
          "Unknown nearer cell blocks", 0.)

    return dict(baseline=baseline, renders=6, source_xy=sources[0],
                first_cell_blocker=missing[32][50]==native[32][50],
                ceiling_xy=ceiling_projection(*sources[0]), tap_xy=taps[0],
                target_native_pixels=sum(bad[y][x] == native[y][x] for x, y in sources),
                same_cell_transmitted=sum(clean[y][x] != native[y][x] for x, y in axis),
                same_cell_invalid_controls=len(axis), blocked_tap_controls=6,
                alpha_exact=True, comparisons=comparisons)


def reflection_tests(runner, baseline=False):
    """Isolate a submerged receiver, outside the visible exit footprint."""
    from validate_gpu import require
    from validate_gpu_water_transport import render_resolve
    from validate_gpu_water_underwater import finite_pool_scene

    scene = finite_pool_scene()
    options = dict(WATER_UNDERWATER=1, WATER_SCREEN_REFLECTIONS=1,
                   WATER_REFLECTION_STRENGTH=1., WATER_TRACE_TILES=0,
                   WATER_REFLECTION_STEPS=128, WATER_REFRACTION=0, WATER_FOAM=0)
    textures = scene['textures']
    up, incident, surface = scene['up'], scene['rays'][34][49], scene['front'][34][49]
    cosine = sum(a*b for a, b in zip(up, incident))
    require(1.333**2*(1.-cosine**2) > 1., 'Not a TIR ray')
    direction = tuple(d-2.*cosine*u for d, u in zip(incident, up))
    start = tuple(p-.01*u for p, u in zip(surface, up))

    def project(t):
        x, y, z = [p+t*v for p, v in zip(start, direction)]
        return 48.-32.*x/z, 32.-32.*y/z

    # Intersect the real floor at -3 m. The shader then solves against
    # the sampled W1 plane at the center of that cell, in view Z.
    x, y = map(math.floor, project(2.99/cosine))
    depth = textures['depthtex1'][y][x][0]
    distance = 1./((1.-depth)/.05+depth/128.)
    u, v = project((-distance-start[2])/direction[2])
    require((x, y) == (49, 11) and .5 < u-x < 1. and 0. < v-y < .5, 'TIR projection changed')
    taps = [(x+1,y), (x,y-1), (x+1,y-1)]
    for i, j in [(x,y), *taps]:
        require(scene['front'][j][i] is None and scene['classes'][j][i] == 'floor',
                'Expected a directly visible floor')

    def sample(edits):
        inputs = dict(textures)
        for name, (i,j), value in edits:
            if inputs[name] is textures[name]:
                inputs[name] = [row[:] for row in inputs[name]]
            inputs[name][j][i] = value
        frame = render_resolve(runner, dict(scene, textures=inputs), options, label='Pool TIR')
        require(frame[34][49][3] == native[3], 'Changed TIR alpha')
        return frame[34][49]

    native = textures['colortex0'][34][49]
    clear = sample([])
    require(abs(clear[1]-native[1]) > .001, 'Did not reach the floor')
    rows = []
    for tap, key, value in zip(taps, ('depthtex0','colortex7','colortex8'),
                               ((.25,0.,0.,1.), (0.,1.,0.,.3), (1.,0.,0.,0.))):
        center = sample([(key,(x,y),value)])
        require(center == (clear if baseline and key != 'colortex8' else native),
                'TIR center visibility: '+key)
        bright = [('colortex5',tap,(4.,0.,0.,1.))]
        open_tap = sample(bright)
        masked = sample(bright + [(key,tap,value)])
        require(open_tap[0]-clear[0] > .01, 'TIR interpolation not exercised: '+key)
        expected = open_tap if baseline else clear
        require(max(abs(a-b) for a,b in zip(masked, expected)) < 2e-6, 'TIR tap visibility: '+key)
        rows.append(dict(channel=key, tap=tap, center_native=center == native,
                         open_red=open_tap[0], blocked_red=masked[0]))
    return dict(source_xy=(49,34), projected=(u,v), floor_xy=(x,y), clear=clear,
                native=native, alpha_exact=True, renders=10, controls=rows)
