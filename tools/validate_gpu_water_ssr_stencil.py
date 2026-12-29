"""Sweep paired reflection stencils across projected depth discontinuities.

Use the production reconstruction on accepted hits. The central crop has
the exact pixel pitch of a larger viewport. Inputs and lighting are
synthetic. No game, Iris execution or visibility trace is needed.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as glsl
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_ssr_limits as limits
from validate_water_waves import f32

N = 41
VIEWS = ((192, 70), (512, 70), (1080, 70), (2160, 70), (1080, 45), (1080, 100))
OFFSETS = (.04, .18, .31, .40, .48)
SHAPES = ('axis', 'edge', 'diagonal')
DARK = (0., 0., 0., 1.)


def scene(height, fov):
    focal = height / (N * math.tan(math.radians(fov) * .5))
    depth, matrices = limits.projection(focal)
    color, window, share = [limits.grid(N, v) for v in (limits.EMPTY, limits.CLEAR, (-1., 0., 0., 1.))]
    queries, cases = [], []
    for i, (dx, dy) in enumerate(limits.AXES):
        for sign in (-1, 1):
            tx, ty = -sign * dy, sign * dx
            x = 6 + 4*(2*i + int(sign > 0))
            for j, shape in enumerate(SHAPES):
                edge, diagonal = shape == 'edge', shape == 'diagonal'
                for planar in (False, True):
                    y = 10 + 4*(2*j + int(planar))
                    # At axial hits the opposing column is 100 m away and
                    # the center is 10 m away. A real plane requires the
                    # bright column at 10/1.9 m. Put it at 9 m for the step.
                    # For diagonal hits the cross stays planar in both cases.
                    a, b = (.65, .175) if diagonal else (.9, 0.)
                    for u, v in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):
                        if edge and v > 0:
                            continue
                        px, py = x + dx*u + tx*v, y + dy*u + ty*v
                        lamp = u == 1 and v == int(diagonal)
                        meters = 10. / (1. + a*u + b*v)
                        if lamp and not planar:
                            meters = 9.
                        # Quantize the shared opaque window depth to D24.
                        z = depth(meters)[0]
                        z = f32(round(z * 16777215.) / 16777215.)
                        window[py][px] = (z, 0., 0., 1.)
                        color[py][px] = limits.BRIGHT if lamp else DARK
                        share[py][px] = (.5, 0., 0., 1.)
                    for shift in OFFSETS:
                        drift = shift if diagonal else 0.
                        queries.append((x + .5 + dx*shift + tx*drift, y + .5 + dy*shift + ty*drift, 0., 1.))
                        cases.append((shape, planar, shift*(drift if diagonal else 1.)))
    textures = [('colortex5', color, 'RGBA16F'), ('colortex6', window, 'R32F'),
                ('depthtex1', window, 'R32F'), ('colortex9', share, 'R16F'), ('queries', [queries], 'RGBA32F')]
    return textures, matrices, cases


def measure(runner, tree):
    digest = bind(tree)
    src = '#version 330 compatibility\n' + glsl.expand(glsl.SHADERS/'lib/water_reflection_filter.glsl') + limits.FILTER
    program = runner.pair('composite1', wrapper=src)
    rows = []
    for height, fov in VIEWS:
        textures, matrices, cases = scene(height, fov)
        image = runner.render('SSR depth continuity', program, len(cases), 1, textures, matrices)[0]
        require(len(image) == len(cases), 'Incomplete stencil readback')
        for shape in SHAPES:
            step, plane = [], []
            for (kind, planar, weight), sample in zip(cases, image):
                if kind != shape:
                    continue
                require(sample[3] == 1. and all(map(math.isfinite, sample)), 'Invalid reconstruction')
                if planar:
                    plane.append(max(abs(v-weight*c) for v, c in zip(sample[:3], limits.BRIGHT)))
                else:
                    require(all(0. <= v <= c for v, c in zip(sample[:3], limits.BRIGHT)), 'Out of range')
                    step.append(max(sample[:3]))
            require(len(step) == len(plane) == 8*len(OFFSETS), 'Missing orientation')
            rows.append(dict(height=height, fov=fov, shape=shape, controls=len(plane), steps=len(step),
                             plane_max_error=max(plane), leaks=sum(v>0. for v in step),
                             step_peak=max(step), step_peak_at_04=max(step[OFFSETS.index(.40)::len(OFFSETS)])))
    require(gpu.shader_digest() == digest, 'Input changed')
    print(digest[:9], 'leaks', sum(r['leaks'] for r in rows), 'peak', max(r['step_peak'] for r in rows),
          'planar error', max(r['plane_max_error'] for r in rows), flush=True)
    return dict(shader_sha256=digest, rows=rows)


def check(result, old):
    rows = result['rows']
    require(all(r['plane_max_error'] < .0001 for r in rows), 'Lost planar footprint')
    if old:
        require(all(any(r['leaks'] and r['shape'] == s for r in rows) for s in SHAPES),
                'Baseline leak not reproduced')
    else:
        require(all(r['leaks'] == 0 for r in rows), 'Cross-depth contamination')


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    p.add_argument('--baseline', type=Path)
    p.add_argument('--report', type=Path, required=True)
    p.add_argument('--cxx', default=shutil.which('g++'))
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t.resolve() not in path.parents
            for t in (args.shaders, args.baseline) if t), 'Need new report outside shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='ssr-stencil-') as tmp:
        with sequence(Path(tmp), args.cxx) as runner:
            before = measure(runner, args.baseline) if args.baseline else None
            after = measure(runner, args.shaders)
    if before:
        check(before, True)
    check(after, False)
    report = dict(ok=True, scope=__doc__, shader_sha256=after['shader_sha256'], graphics=runner.gl,
                  crop=N, views=VIEWS, offsets_px=OFFSETS, bright=limits.BRIGHT,
                  directions=limits.AXES, center_m=10, false_bright_m=9, baseline=before, after=after)
    gpu.write_text(path, json.dumps(report, allow_nan=False, indent=2)+'\n')


if __name__ == '__main__':
    main()
