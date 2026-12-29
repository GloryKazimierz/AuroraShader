"""One native OpenGL draw of a top-down shoreline at closely spaced pixel scales.

Run with -B, --report <new JSON> and optionally --shaders <pack/shaders>.
--baseline asserts the previous .45 m ring-tap discontinuity instead of a pass.
No Minecraft/Iris integration or in-world performance claim.
"""
import argparse
import json
import math
from pathlib import Path
import re
import shutil
import struct
import tempfile

import compile_glsl as glsl
import validate_gpu as gpu
import validate_gpu_water_transport as transport
from validate_gpu import require
from validate_water_waves import f32

# A half-open land/water boundary sits exactly on a pixel edge. The old .45 m
# tap changes from two pixels to one at .300 m/px. Avoid the exact tie.
SCALES = (.270, .280, .290, .295, .299, .2995, .3005, .301, .305, .310, .320, .330)
# Extra samples around the old hard cutoff and beyond the new fade.
# Preserve every 1 cm sample. In the steep part even the analytic curve
# changes by >.04 per cm, so also measure each intermediate half-step.
FAR_SCALES = tuple(sorted((.34, .3495, .3505, .60) +
                          tuple(n/100. for n in range(36, 57)) +
                          tuple((n+.5)/100. for n in range(38, 50))))
PANELS = ('bank', 'open', 'glass', 'two_layers', 'depth_mismatch', 'snapshot_depth',
          'snapshot_alpha', 'bad_share', 'sunken', 'blocked_receiver')
PANEL, BAND = 14, 9
OPTIONS = dict(transport.BASE_OPTIONS, WATER_FOAM=1, WATER_WAVES=0, WATER_IMPACT_FOAM=0,
               WATER_IMPACT_RIPPLES=0, WATER_BIOLUMINESCENCE=0, SHADOWS_ENABLED=False,
               IRIS_FEATURE_PER_BUFFER_BLENDING=True)


def fixture(scales=SCALES, band=BAND):
    # Every band represents a different camera altitude. Only sample its center
    # row, keeping the <=.65 m search clear of adjacent panels and bands.
    width, height = PANEL*len(PANELS), band*len(scales)
    scene = transport.slab_scene(width, height, depth=2., pitch=90.)
    scene['uniforms'].append(('frameTimeCounter', 'f1', (17.,)))
    images = scene['textures']
    proj = next(values for name, _, values in scene['uniforms'] if name == 'gbufferProjection')
    focal_px = height * proj[5] * .5

    def projected(distance):
        return (f32(.5 + .5*(proj[14]/distance - proj[10])), 0., 0., 1.)

    for y in range(height):
        altitude = scales[y//band]*focal_px
        front, back, ledge = map(projected, (altitude, altitude+2., altitude+.4))
        for x in range(width):
            panel = PANELS[x//PANEL]
            if x % PANEL >= PANEL//2 or panel == 'open':
                images['depthtex0'][y][x] = front
                images['depthtex1'][y][x] = images['colortex6'][y][x] = back
                images['colortex7'][y][x] = tuple(scene['up']) + (front[0],)
                if panel == 'blocked_receiver':
                    images['colortex8'][y][x] = (1., 0., 0., 0.)
                continue
            land = ledge if panel == 'sunken' else front
            images['depthtex0'][y][x] = back if panel == 'depth_mismatch' else land
            images['depthtex1'][y][x] = land
            images['colortex6'][y][x] = back if panel == 'snapshot_depth' else land
            images['colortex5'][y][x] = (.28, .19, .08, float(panel != 'snapshot_alpha'))
            images['colortex0'][y][x] = (.28, .19, .08, .5)
            images['colortex7'][y][x] = (0.,)*4
            owner = 1. if panel == 'glass' else 2./255. if panel == 'two_layers' else 0.
            images['colortex8'][y][x] = (owner, 0., 0., 0.)
            if panel == 'bad_share':
                images['colortex9'][y][x] = (-1., 0., 0., 0.)
    return scene


def instrument():
    # Observe the production locals. No substitute distance or shading code.
    source = glsl.expand(glsl.SHADERS/'composite1.fsh')
    source = source.replace('\n', '\nlayout(location=1) out vec4 shoreProbe;\n', 1)
    source, count = re.subn(r'void\s+main\s*\(\s*\)\s*\{', r'\g<0>' +
                            '\n    shoreProbe=vec4(0.0);', source)
    require(count == 1, 'Expected one composite1 entry')
    source, count = re.subn(r'float\s+coverage\s*=\s*waterFoamEvidence\([^;]+;', r'\g<0>' +
                            '\n    shoreProbe=vec4(shore,grain,coverage,max(length(dx),length(dy)));', source)
    require(count == 1, 'Expected one production foam evidence call')
    return source


def expected(distance):
    # Independent CPU oracle for full-grain shore evidence, before lighting.
    if distance < 0:
        return 0.
    t = min(1., max(0., (distance-.02)/.53))
    return .6*(1.-t*t*(3.-2.*t))


def ideal(pitch, column):
    # At coarse resolution only shore evidence fades over the last .2 m/px.
    t = max(0., min(1., (pitch-.35)/.20))
    distance = (column+.5)*pitch
    return expected(distance + (.55-distance)*t*t*(3.-2.*t))


def run(runner, fade=False):
    scales, band = (FAR_SCALES, 5) if fade else (SCALES, BAND)
    scene = fixture(scales, band)
    width, height = scene['width'], scene['height']
    inputs, uniforms = scene['textures'], scene['uniforms']
    pair = runner.pair('composite1', OPTIONS, wrapper=instrument())
    textures = [(name, image, transport.FORMATS[name]) for name, image in inputs.items()]
    frame = runner.render('shore scale', pair, width, height, textures, uniforms,
                          optional=list(inputs)+[u[0] for u in uniforms],
                          extra_targets=((1, 1, 'RGBA32F'),), capture_all=True)
    raw = Path(str(runner.last_output)+'.slot1').read_bytes()
    require(len(raw) == width*height*16, 'Probe size mismatch')
    require(all(all(map(math.isfinite, rgba)) and rgba[3] == inputs['colortex0'][y][x][3]
                for y, row in enumerate(frame) for x, rgba in enumerate(row)), 'Color/alpha failure')
    rows, pitch_error, controls = [], 0., 0
    for i, pitch in enumerate(scales):
        y = i*band + band//2
        for j, panel in enumerate(PANELS):
            sample = []
            for step in range(3):
                x = j*PANEL + PANEL//2 + step
                d, grain, coverage, footprint = struct.unpack_from('<ffff', raw, (y*width+x)*16)
                require(all(map(math.isfinite, (d, grain, coverage, footprint))), 'Nonfinite probe')
                if panel == 'blocked_receiver':
                    require(footprint == 0. and coverage == 0., 'Blocked receiver entered foam')
                else:
                    pitch_error = max(pitch_error, abs(footprint-pitch))
                    require(abs(footprint-pitch) < .001, f'{panel}: inactive or wrong footprint')
                normalized = coverage/(.55+.45*min(1., max(0., grain)))
                require(abs(normalized-expected(d)) < 2e-5 or panel == 'blocked_receiver',
                        f'{panel}: unexpected evidence at {pitch}')
                if panel != 'bank' or step == 2:
                    require(coverage == 0., f'{panel} leaked foam at {pitch}, column {step}')
                    controls += 1
                sample.append((d, coverage, normalized))
            if panel == 'bank':
                rows.append((pitch, sample[0][0], sample[0][1], sample[0][2], ideal(pitch, 0),
                             sample[1][2], ideal(pitch, 1)))

    first = [row[3] for row in rows]
    second = [row[5] for row in rows]
    k = scales.index(.3495 if fade else .2995)
    jump = abs(first[k+1]-first[k])
    peak = max(abs(b-a) for values in (first, second) for a, b in zip(values, values[1:]))
    errors = [max(abs(row[c]-row[c+1]) for row in rows) for c in (3, 5)]
    tests = dict(step_below_004=peak < .04, first_error_below_008=errors[0] < .08,
                 second_error_below_008=errors[1] < .08,
                 shore_brighter=all(a > b for pitch,a,b in zip(scales,first,second) if pitch < .55))
    if fade:
        drift = max(abs((b[3]-a[3])-(b[4]-a[4])) for a,b in zip(rows,rows[1:]))
        tests.update(step_matches_ideal=drift<.001,
                     fully_unresolved=first[-2:]==second[-2:]==[0.,0.],
                     monotone=all(a>=b for a,b in zip(first,first[1:])),
                     bounded_error=max(errors)<.001)
    return dict(native_gpu=runner.gl, scope='Synthetic MRT, top-down, waves off, no Iris/Minecraft',
                draws=1, controls=controls, control_panels=PANELS[1:], max_pitch_error=pitch_error,
                transition=jump, max_adjacent_step=peak, max_error=errors, checks=tests, passed=all(tests.values()),
                columns=['m_per_px', 'first_distance', 'first_coverage', 'first_normalized',
                         'first_ideal', 'second_normalized', 'second_ideal'],
                samples=[[round(v, 6) for v in row] for row in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders', type=Path, default=glsl.SHADERS)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default=shutil.which('g++'))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--baseline', action='store_true')
    mode.add_argument('--fade', action='store_true', help='Probe the transition to subpixel foam')
    args = parser.parse_args()
    require(args.cxx, 'Pass --cxx with a MinGW g++ path')
    path = args.report.resolve()
    require(not path.exists(), 'Use a new report name')
    gpu.SHADERS = glsl.SHADERS = args.shaders.resolve()
    glsl.expand.cache_clear()
    digest = gpu.shader_digest()
    with tempfile.TemporaryDirectory(prefix='shore-', dir=path.parent) as scratch:
        result = run(gpu.Runner(Path(scratch), args.cxx), args.fade)
    require(digest == gpu.shader_digest(), 'Shader sources changed while measuring')
    result.update(shader_sha256=digest, baseline=args.baseline)
    output = json.dumps(result, allow_nan=False, separators=(',', ':'))
    gpu.write_text(path, output+'\n')
    print('Measured', len(result['samples']), 'scales, max error', result['max_error'],
          'max step', result['max_adjacent_step'], 'controls', result['controls'])
    if args.baseline:
        require(not result['passed'] and result['transition'] > .24, 'Old shoreline jump not reproduced')
    else:
        require(result['passed'], 'Shoreline continuity failed')


if __name__ == '__main__':
    main()
