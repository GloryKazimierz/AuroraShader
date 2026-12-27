"""Five native OpenGL draws covering the FFT glint gate in production composite1.

Run python -B tools/validate_gpu_fft_glint_gate.py [--report NEW.json].
The only modified shader is a negative control built in memory and compiled
in the harness scratch directory. No pack sources are rewritten.
"""
import argparse
import json
import math
import shutil
import tempfile
from pathlib import Path

from compile_glsl import ROOT, SHADERS, expand
from validate_gpu import Runner, require, shader_digest, write_text
from validate_gpu_depth import matrix_uniform, rotation_inverse
from validate_gpu_water_transport import FORMATS, slab_scene
from validate_water_waves import unit


def dot(a, b):
    return sum(i*j for i, j in zip(a, b))


def exercise(runner):
    w = h = 33
    x, y = w//2, 30
    # Reuse paired surface and bed depths from a perspective projection.
    # Rotate the world frame only. The normal, light, ray and depth records
    # then match exactly at the same pixel in both the flat and inclined case.
    scene = slab_scene(w, h, depth=2., pitch=28.)
    normal = scene['up']
    point = scene['front'][y][x]
    view = unit(tuple(-q for q in point))
    light = tuple(2*dot(normal, view)*n-v for n, v in zip(normal, view))
    require(dot(normal, view) > .05, 'Expected a front-facing water surface')
    textures = [(k, img, FORMATS[k]) for k, img in scene['textures'].items()]
    # Valid current-frame moments at all three atlas addresses, no simulation needed.
    moments = [[(0.,)*4]*3 for _ in range(66)]
    moments[64] = [(.001, .0002, .0002, .00004), (.0006, .0001, .0001, .00002), (.00025, .000004, .000004, .00000005)]
    moments[65][0] = (17., 0., 1., 0.)
    textures.append(('waterFftMomentSampler', moments, 'RGBA32F'))
    flags = dict(IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True,
                 IRIS_FEATURE_PER_BUFFER_BLENDING=True, WATER_OPTICS=1, WATER_FFT=1,
                 WATER_WAVES=1, WATER_SURFACE_DETAIL=1, WATER_WAVE_STRENGTH=.6,
                 WATER_SCREEN_REFLECTIONS=0, WATER_REFLECTION_STRENGTH=0.,
                 WATER_FOAM=0, SHADOWS_ENABLED=False, FOG_ENABLED=0)
    on = dict(flags, WATER_CELESTIAL_GLINT=1)
    pairs = {'off': runner.pair('composite1', dict(flags, WATER_CELESTIAL_GLINT=0)),
             'on': runner.pair('composite1', on)}
    source = expand(SHADERS/'composite1.fsh')
    gate = 'if ((mat3(gbufferModelViewInverse) * point).y >= 0.0) return scene;'
    require(source.count(gate) == 1, 'Update negative control for the current FFT guard')
    pairs['unguarded'] = runner.pair('composite1', on, wrapper=source.replace(gate, ''))

    results = {}
    for pitch, label in ((28., 'flat'), (18.3, 'incline')):
        model = rotation_inverse(-math.radians(pitch))
        up = model[1][:3]
        require(dot(up, normal) >= .95 and dot(up, light) > .01, 'Surface or sun ineligible')
        u = {n: (n, k, value) for n, k, value in scene['uniforms']}
        u.update(gbufferModelViewInverse=('gbufferModelViewInverse', 'm4', matrix_uniform(model)),
                 upPosition=('upPosition', 'f3', up), sunPosition=('sunPosition', 'f3', light),
                 shadowLightPosition=('shadowLightPosition', 'f3', light),
                 moonPhase=('moonPhase', 'i1', (0,)), frameTimeCounter=('frameTimeCounter', 'f1', (17.,)))
        above, below = [], []
        for j, row in enumerate(scene['front']):
            for i, p in enumerate(row):
                (above if dot(up, p) > 0 else below).append((i, j))
        images = {}
        for variant in (('off', 'on') if label == 'flat' else ('off', 'on', 'unguarded')):
            optional = set(u) | {name for name, _, _ in textures}
            if variant != 'off':
                optional -= {'waterFftMomentSampler', 'depthtex0', 'colortex7', 'colortex8',
                             'shadowLightPosition', 'gbufferModelViewInverse', 'gbufferProjectionInverse'}
            image = runner.render(label+' '+variant, pairs[variant], w, h, textures,
                                  list(u.values()), optional=optional)
            require(all(all(math.isfinite(c) for c in pixel)
                        and pixel[3] == scene['textures']['colortex0'][j][i][3]
                        for j, row in enumerate(image) for i, pixel in enumerate(row)),
                    'Nonfinite result or modified alpha')
            images[variant] = image

        def delta(i, j, variant='on'):
            return max(abs(a-b) for a, b in zip(images[variant][j][i][:3], images['off'][j][i][:3]))

        probe = delta(x, y)
        height = dot(up, point)
        below_peak = max(delta(i, j) for i, j in below)
        above_peak = max((delta(i, j) for i, j in above), default=0.)
        row = dict(pitch_deg=pitch, surface_tilt_deg=28.-pitch, probe_height_m=height,
                   probe_rgb_delta=probe, below_eye_pixels=len(below), above_eye_pixels=len(above),
                   below_eye_max_delta=below_peak, above_eye_max_delta=above_peak)
        require(below_peak > .003, 'No downward glint on '+label)
        if label == 'flat':
            require(not above and height < 0 and probe > .003, 'Flat positive control failed')
        else:
            require(height > 0 and above and above_peak == 0., 'Upward FFT glint leak')
            unguarded = delta(x, y, 'unguarded')
            require(unguarded > .003, 'Removing the guard did not reproduce the leak')
            require(all(delta(i, j, 'unguarded') == delta(i, j) for i, j in below),
                    'Guard changed a downward-facing glint')
            row['unguarded_probe_rgb_delta'] = unguarded
        results[label] = row
    return dict(size=[w, h], probe=[x, y], draws=5, cases=results,
                scope='Native composite1, synthetic perspective depths and FFT moments. '
                      'One in-memory guard removal. No Minecraft or Iris execution.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--expect-sha256')
    parser.add_argument('--cxx', default=shutil.which('g++') or 'g++')
    args = parser.parse_args()
    if args.report:
        folder = args.report.parent.resolve(strict=True)
        require(folder == ROOT or ROOT in folder.parents, 'Choose a report folder inside the project')
        require(not args.report.exists(), 'Choose an unused report name')
    digest = shader_digest()
    if args.expect_sha256:
        require(digest == args.expect_sha256, 'Unexpected shader tree '+digest)
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='fft-glint-') as folder:
        runner = Runner(Path(folder), args.cxx)
        report = exercise(runner)
        require(shader_digest() == digest, 'Shader tree changed during validation')
        report.update(ok=True, shader_sha256=digest, gl=runner.gl)
    if args.report:
        write_text(args.report, json.dumps(report, indent=2, allow_nan=False)+'\n')
    print('PASS: FFT glint gate', json.dumps(report, allow_nan=False))


if __name__ == '__main__':
    main()
