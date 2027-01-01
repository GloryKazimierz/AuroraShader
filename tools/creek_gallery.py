"""Native lantern reflections for a shallow current flowing toward (7, -1).

The synthetic stream isolates waterFlowFrame. Six frames use the same wall,
camera and depth as the level control. Only the captured normals vary.
"""
from hashlib import sha256
import math
from pathlib import Path

import compile_glsl as glsl
import render_water_harmonics as stream
import render_water_ray_budget as wall
from render_water_shore_breakup import bind
from validate_gpu import require
from validate_gpu_water_diagonal import IDENTITY


def compare(runner, trees, dest):
    """Write seven native crops and return RGB and current RMS in one fixed band."""
    require(set(trees) == {'baseline', 'candidate'}, 'Expected two stream revisions')
    require((wall.N, wall.F) == (320, 256) and stream.TIMES == (49.5, 50., 50.5),
            'Update the stream projection or clocks')
    old = 'normalize(vec2(-2.,-1.))'
    require(stream.FIELD.count(old) == 1, 'Stream heading hook changed')
    field_code = stream.FIELD.replace(old, 'normalize(vec2(7.,-1.))')
    dest = Path(dest).resolve()
    require(all(Path(tree).resolve() not in (dest, *dest.parents) for tree in trees.values()),
            'Place the gallery outside both shader trees')
    dest.mkdir(parents=True, exist_ok=True)
    textures, uniforms = wall.fixture(0.)
    base = next(v for k, v, _ in textures if k == 'colortex7')
    optional = [k for k, _, _ in textures + uniforms
                if k not in ('colortex5', 'colortex6', 'colortex7', 'depthtex1')]
    band = [(x, y) for y in range(-58, -38) for x in range(-76, 76)]
    settings = dict(WATER_WAVE_STRENGTH=.6, WATER_WAVE_SPEED=1)
    files, stats = {}, {}

    def save(frame, name):
        path = dest / ('creek-' + name + '.png')
        crop = [[wall.sample(frame, x, y) for x in range(-85, 85)] for y in range(-65, 11)]
        wall.bench.png(path, wall.bench.display_rows(crop))
        files[path.name] = sha256(path.read_bytes()).hexdigest()
        return path.name

    for label in ('baseline', 'candidate'):
        tree = Path(trees[label]).resolve()
        digest = bind(tree)
        source = ('#version 330 compatibility\n' + glsl.expand(tree / 'lib/water_filtered_waves.glsl')
                  + '\n' + glsl.expand(tree / 'lib/water_flow.glsl') + field_code)
        probe = runner.pair('composite1', settings, wrapper=source)
        resolve = runner.pair('composite1', wall.OPTIONS)
        final = runner.pair('final', wall.OPTIONS)

        def display(inputs):
            hdr = runner.render('Creek reflection', resolve, wall.N, wall.N, inputs, uniforms, optional=optional)
            frame = runner.render('Creek display', final, wall.N, wall.N, [('colortex0', hdr, 'RGBA32F')])
            require(wall.bench.finite_image(hdr) and wall.bench.finite_image(frame), 'Invalid reflection')
            return frame

        control = display(textures)
        signature = sha256(runner.last_output.read_bytes()).hexdigest()
        if label == 'baseline':
            flat, reference = control, signature
            save(flat, 'flat')
        else:
            require(signature == reference, 'Level reflection changed')
        samples = []
        for clock in stream.TIMES:
            field = runner.render('Creek normals', probe, wall.N, wall.N, uniforms=[
                ('frameTimeCounter', 'f1', (clock,)), ('cameraPositionInt', 'i3', (0, 0, 0)),
                ('cameraPositionFract', 'f3', (0., 0., 0.)), ('gbufferModelViewInverse', 'm4', IDENTITY)])
            require(wall.bench.finite_image(field) and all(abs(sum(v*v for v in q[:3])-1.) < .001
                    for a, b in zip(field, base) for q, p in zip(a, b) if p[3]), 'Invalid stream normal')
            normals = [[q[:3] + (p[3],) for q, p in zip(a, b)] for a, b in zip(field, base)]
            frame = display([(k, normals if k == 'colortex7' else v, f) for k, v, f in textures])
            slope = math.sqrt(sum(wall.sample(field, x, y)[3]**2 for x, y in band) / len(band))
            rgb = math.sqrt(sum((u-v)**2 for x, y in band for u, v in zip(
                wall.sample(frame, x, y)[:3], wall.sample(flat, x, y)[:3])) / (3*len(band)))
            samples.append(dict(seconds=clock, slope_rms=slope, rgb_rms=rgb,
                                file=save(frame, f'{label}-{round(clock*10)}'),
                                display_sha256=sha256(runner.last_output.read_bytes()).hexdigest()))
        stats[label] = dict(shader_sha256=digest, samples=samples)
        require(bind(tree) == digest, 'Stream source changed')
    a, b = (stats[k]['samples'] for k in ('baseline', 'candidate'))
    require(a[1]['slope_rms'] < .25*min(a[0]['slope_rms'], a[2]['slope_rms']), 'Missing half-cycle dip')
    require(min(s['slope_rms'] for s in b) > 3*a[1]['slope_rms'], 'Weak current after correction')
    require(b[1]['rgb_rms'] > a[1]['rgb_rms'], 'Window reflection did not recover')
    return dict(ok=True, scope=__doc__, graphics=runner.gl, viewport=[wall.N]*2, crop=[170, 76],
                slope_xz=[7, -1], grade=math.sqrt(2.)/8, options=wall.OPTIONS, flow=settings,
                band='x [-76,76), y [-58,-38) on the unrolled wall. RGB RMS uses final minus flat.',
                flat_sha256=reference, files=files, **stats)
