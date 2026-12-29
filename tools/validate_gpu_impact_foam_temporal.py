"""Native waterfall foam feedback regression. No game or performance claims.

Run with --shaders PATH --report NEW.json. Optional --baseline PATH selects
the pre-foam-mask shader tree for a paired reproduction of the missing guard.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import struct
import tempfile
from unittest.mock import patch

import compile_glsl
import validate_gpu as gpu
import validate_gpu_impact_bank_rays as bank
from render_water_shore_breakup import bind
from validate import routing, select
from validate_gpu import quote, require
from validate_gpu_depth import matrix_uniform

W, H = bank.W, bank.H
PIXEL = struct.Struct('<4f')
FORMATS = dict(bank.FORMATS, colortex0='RGBA16F', colortex3='RGBA16F', colortex12='RGBA32F',
               colortex13='RGBA16F', colortex14='RG32F')
CASES = {'foam': (1, 0), 'both': (1, 1), 'ripples': (0, 1), 'persistent': (2, 0)}


def save(path, rows):
    with path.open('xb') as out:
        for row in rows:
            out.write(b''.join(PIXEL.pack(*p) for p in row))
    return path


def fixture(r, opts, scene=None):
    """Match the existing packed-bank optics regression, plus the calm lip."""
    imp = bank.imp
    eye = (.018, 1.6, .15 + 1.6 / math.tan(math.radians(25.)))
    reference_view = scene is None
    if reference_view:
        scene = imp.Scene('packed-bank', eye=eye, packed=True, bottom=.001, sheet_z=-.001)
    else:
        eye = scene.eye
    r.face_programs = {}
    r.depth_pair = None
    with patch.object(imp, 'W', W), patch.object(imp, 'H', H), patch.object(bank, 'FLAGS', opts):
        cam = imp.Camera(eye, target=(.018, 0., .15), fov=math.degrees(2 * math.atan(.5 * H / bank.FOCAL)))
        images = bank.fbo_inputs(r, scene, cam, opts['WATER_IMPACT_RIPPLES'], .04)
        regions = bank.gate(cam, images)
        for y, row in enumerate(images['colortex8']):
            for x, p in enumerate(row):
                if round(p[0] * 255) != 1 or p[3] != 0:
                    continue
                wx, wy, wz = cam.point(x, y, images['depthtex0'][y][x][0])
                if abs(wx) <= .85 and abs(wy) <= .002 and .005 < wz < .025:
                    regions[x, y] = 'lip'
    # Two source contrasts, as in validate_gpu_impact_temporal.py.
    for row in images['colortex5']:
        for x, p in enumerate(row):
            if max(p[:3]) > .15:
                gain = .19 if x < W // 2 else .73
                row[x] = tuple(.32 + gain * (c - .32) for c in p[:3]) + (1.,)
    paths = {name: save(r.scratch / (name + '.bin'), img) for name, img in images.items()}
    blocked = save(r.scratch / 'blocked.bin',
                   (((1., 0., 0., 0.) if round(p[0] * 255) == 254 else p for p in row)
                    for row in images['colortex8']))
    groups = {k: sorted(y * W + x for (x, y), reg in regions.items() if reg == k)
              for k in ('lip', 'inner', 'outer', 'distant')}
    if reference_view:
        require(min(map(len, groups.values())) > 100, 'Insufficient packed-bank samples')
    return cam, paths, blocked, groups


def uniforms(cam, frame):
    seconds = 17. + frame / 60.
    with patch.object(bank.imp, 'W', W), patch.object(bank.imp, 'H', H):
        u = {name: (kind, values) for name, kind, values in bank.uniforms(cam, seconds, 'off')}
    u.update(gbufferPreviousProjection=('m4', matrix_uniform(cam.proj)),
             gbufferPreviousModelView=('m4', matrix_uniform(cam.model)),
             previousCameraPositionInt=u['cameraPositionInt'],
             previousCameraPositionFract=u['cameraPositionFract'],
             frameCounter=('i1', (200 + frame,)), frameTime=('f1', (1./60.,)),
             currentDate=('i3', (2026, 12, 3)), currentTime=('i3', (12, 0, int(seconds))))
    return u


def program(r, name, opts):
    src = compile_glsl.expand(gpu.SHADERS / (name + '.fsh'))
    selected, _ = select(src, opts)
    return r.pair(name, opts), routing(selected)


def draw(r, stem, stage, textures, u):
    """Slots are compact. Iris logical indices are kept in the returned mapping."""
    (v, f), targets = stage
    base = r.scratch / (stem + '.raw')
    manifest = base.with_suffix('.txt')
    lines = [f'shaders {quote(v)} {quote(f)}', f'target {W} {H} RGBA16F {quote(base)}']
    outputs = {0: base}
    for slot, idx in enumerate(targets[1:], 1):
        lines.append(f'color_target {slot} {slot} {FORMATS["colortex" + str(idx)]}')
        outputs[idx] = Path(str(base) + '.slot' + str(slot))
    if len(targets) > 1:
        lines.append('capture_all')
    for name, path in textures.items():
        lines.append(f'texture {quote(name)} {W} {H} {FORMATS[name]} {quote(path)}')
    for name, (kind, values) in u.items():
        lines.append('uniform ' + quote(name) + ' ' + kind + ' ' + ' '.join(map(str, values)))
    manifest.write_text('\n'.join(lines) + '\n', encoding='utf8')
    result = r.call('--render', manifest)
    require(result['read_format'] == 'RGBA16F' and len(result['color_targets']) == len(targets),
            'Wrong native framebuffer')
    return outputs


def pixels(path, indices):
    data = path.read_bytes()
    require(len(data) == W * H * PIXEL.size, 'Truncated readback')
    return [PIXEL.unpack_from(data, i * PIXEL.size) for i in indices]


def run_case(r, name, frames, before, sample_groups=None):
    foam, ripple = CASES[name]
    opts = {**bank.imp.OPTS, **bank.FLAGS, 'SCENE_COLOR_MODE': 1, 'WATER_IMPACT_RIPPLES': ripple,
            'WATER_FOAM': foam, 'WATER_IMPACT_FOAM': int(foam > 0), 'WATER_TEMPORAL': 1,
            'BLOOM_STRENGTH': 0.}
    c1 = program(r, 'composite1', opts)
    c5 = program(r, 'composite5', opts)
    frozen = program(r, 'composite1', dict(opts, WATER_WAVE_SPEED=0))
    regular = (0, 13, 14) if foam == 2 else (0,)
    mask = bool(ripple or (foam and not before))
    require(c1[1] == regular + ((9,) if mask else ()) and frozen[1] == regular and c5[1] == (0, 12),
            'Unexpected temporal attachment routing')
    cam, tex, blocked, groups = fixture(r, opts)
    if sample_groups is not None:
        sample_groups.update(groups)
    indices = [i for group in groups.values() for i in group]
    zero = r.scratch / 'zero.bin'
    zero.write_bytes(bytes(W * H * PIXEL.size))
    if foam == 2:
        tex.update(colortex13=zero, colortex14=zero)
    hashes = [hashlib.sha256(draw(r, 'freeze' + str(i), frozen, tex, uniforms(cam, i))[0].read_bytes()).hexdigest()
              for i in (0, 12)]
    require(hashes[0] == hashes[1], 'Frozen speed animated')
    history = zero
    first = None
    digest = hashlib.sha256()
    count = len(indices)
    low, high = [math.inf] * count, [-math.inf] * count
    error, exit_error = [0.] * count, [0.] * count
    temporal = {k: tex[k] for k in ('colortex7', 'colortex8', 'depthtex0')}
    temporal['colortex3'] = zero
    # Add then remove the falling-sheet tags. Keep color and depth fixed at the inputs.
    for frame in range(-1, frames + 2):
        on = 0 <= frame < frames
        jitter = frame == frames + 1
        u = uniforms(cam, frame)
        side = str(frame)
        fields = tex if on else dict(tex, colortex8=blocked)
        scene = draw(r, 'scene' + side, c1, fields, u)
        if foam == 2:
            tex.update(colortex13=scene[13], colortex14=scene[14])
        data = bytearray(scene[0].read_bytes())
        digest.update(data)
        if jitter:
            for i in groups['distant']:
                offset = i * PIXEL.size
                p = PIXEL.unpack_from(data, offset)
                step = .003 if (i % W + i // W) % 2 else -.003
                PIXEL.pack_into(data, offset, *(max(0., c + step) for c in p[:3]), p[3])
            scene[0].write_bytes(data)
        temporal.update(colortex0=scene[0], colortex8=fields['colortex8'], colortex12=history)
        markers = [0.] * count
        if mask:
            temporal['colortex9'] = scene[9]
            markers = [p[0] for p in pixels(scene[9], indices)]
            require(all(m in (0., 1.) for m in markers), 'Invalid R16F marker')
        if on:
            if first is None:
                first = markers
            require(first == markers, 'Marker varies with animation phase')
        else:
            require(not any(markers), 'Missing sheet tags still marked')
        feedback = draw(r, 'history' + side, c5, temporal, u)
        history = feedback[12]
        state = pixels(history, indices)
        current, actual = pixels(scene[0], indices), pixels(feedback[0], indices)
        for k, (m, p, q, s) in enumerate(zip(markers, current, actual, state)):
            require(s[3] == 2. if m else 0. < s[3] < 1., 'Wrong history validity')
            require(p[3] == q[3] and all(map(math.isfinite, p + q)), 'Changed alpha or invalid RGB')
            delta = bank.difference(p, q)
            if on:
                value = bank.imp.luma(p)
                low[k], high[k] = min(low[k], value), max(high[k], value)
                error[k] = max(error[k], delta)
            elif frame == frames:
                exit_error[k] = delta
        if jitter:
            distant = len(groups['distant'])
            smoothed = sum(bank.difference(p, q) > .0004 for p, q in zip(current[-distant:], actual[-distant:]))
            require(smoothed > 100, 'Stationary water lost temporal filtering')
    metrics = {}
    offset = 0
    for group, ids in groups.items():
        zone = range(offset, offset + len(ids))
        offset += len(ids)
        moving = [i for i in zone if high[i] - low[i] > .0001]
        marked = sum(first[i] == 1. for i in zone)
        active = bool((foam and group in ('lip', 'inner')) or (ripple and group in ('inner', 'outer')))
        protected = bool((ripple and group in ('inner', 'outer')) or (not before and active))
        if active:
            require(len(moving) > 20, f'{name}/{group} has insufficient visible movement')
        else:
            require(not moving, f'{name}/{group} unexpected movement')
        if protected:
            require(marked > 20 and all(first[i] for i in moving), f'Missing guard {name}/{group}')
            require(all(error[i] == exit_error[i] == 0. for i in zone if first[i]),
                    f'Color history leaked at {name}/{group}')
        else:
            require(not marked, f'Unexpected guard {name}/{group}')
            if active:
                require(sum(error[i] > .0001 for i in moving) > 10, 'Baseline did not reproduce leakage')
        metrics[group] = dict(samples=len(ids), animated=len(moving), marked=marked,
                              altered=sum(error[i] > 0. for i in moving),
                              peak_rgb_error=max((error[i] for i in moving), default=0.),
                              median_peak_rgb_error=statistics.median(error[i] for i in moving) if moving else 0.,
                              peak_exit_rgb_error=max((exit_error[i] for i in moving), default=0.))
    return dict(metrics=metrics, targets=c1[1], frozen_targets=frozen[1], frozen_sha256=hashes[0],
                scene_sha256=digest.hexdigest(), distant_noise_filtered=smoothed)


def main(sequence=gpu.Runner):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--frames', type=int, default=24, choices=(8, 24))
    parser.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args = parser.parse_args()
    out = args.report.resolve()
    roots = [t.resolve() for t in (args.baseline, args.shaders) if t]
    require(not out.exists() and all(t not in out.parents for t in roots),
            'Choose a new report path outside both shader trees')
    reports = {}
    driver = None
    for label, shaders in (('baseline', args.baseline), ('candidate', args.shaders)):
        if shaders is None:
            continue
        digest = bind(shaders)
        cases = {}
        for case in CASES:
            with tempfile.TemporaryDirectory(dir=out.parent, prefix='foam-feedback-') as tmp:
                runner = sequence(Path(tmp), args.cxx)
                row = run_case(runner, case, args.frames, label == 'baseline')
                if driver is None:
                    driver = runner.gl
                require(driver == runner.gl, 'Driver changed')
                if label == 'candidate' and 'baseline' in reports:
                    prior = reports['baseline']['cases'][case]
                    for field in ('scene_sha256', 'frozen_sha256'):
                        require(prior[field] == row[field], 'Changed pre-temporal RGB or alpha: ' + case)
                cases[case] = row
                print(label, case, row['metrics'], flush=True)
        require(gpu.shader_digest() == digest, 'Shader changed during regression')
        reports[label] = dict(shader_sha256=digest, cases=cases)
    payload = dict(ok=True, gl=driver, active_frames=args.frames, fps=60, viewport=[W, H],
                   scope='Static camera. Native packed waterfall capture and composite1 to composite5, '
                         'bloom disabled. Analytical rock wall. RGB errors are maximum channel differences '
                         'in linear HDR against the current RGBA16F scene. No game or frame-time measurement.',
                   **reports)
    with out.open('x', encoding='utf8') as fp:
        json.dump(payload, fp, indent=2, allow_nan=False)


if __name__ == '__main__':
    main()
