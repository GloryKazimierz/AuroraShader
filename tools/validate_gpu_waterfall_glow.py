"""Compare two native composite1 builds over one synthetic waterfall per ripple mode.

Run with --baseline OLD/shaders --shaders NEW/shaders --report NEW.json
and optionally --plate NEW.png. Keep the project's tools on PYTHONPATH.
The plate is a mapped crop of GPU readbacks. No final pass, bloom, game or timing.
"""
import argparse
import copy
from hashlib import sha256
import json
import math
from pathlib import Path
import statistics
import tempfile

import compile_glsl as glsl
import validate_gpu as gpu
import validate_gpu_impact_foam_temporal as test
from render_water_bench import png
from render_water_shore_breakup import bind
from render_water_shore_scale import typeset
from validate_gpu import require

W, H, PIXEL = test.W, test.H, test.PIXEL
N = W * H
luma = test.bank.imp.luma
NIGHT = (.060, .092, .155)
FOG = (.011, .024, .058)
# Name, frame at 60 Hz relative to t=17 s, texture variant, speed, emission.
COMMON = (('day', 0, 'day', 1, 1), ('night_a', 0, 'night', 1, 1),
          ('night_b', 15, 'night', 1, 1))
CONTROLS = (('no_sheet_tag', 0, 'untagged', 1, 1), ('dark', 0, 'dark', 1, 1),
            ('lamp_no_sky', 0, 'lamp', 1, 1), ('frozen_a', 0, 'night', 0, 1),
            ('frozen_b', 15, 'night', 0, 1), ('glow_off', 0, 'night', 1, 0))


def settings(ripples):
    return {**test.bank.imp.OPTS, **test.bank.FLAGS, 'SCENE_COLOR_MODE': 1,
            'WATER_IMPACT_RIPPLES': ripples, 'WATER_BIOLUMINESCENCE': 1,
            'WATER_IMPACT_FOAM': 1, 'WATER_FOAM': 1, 'WATER_WAVE_STRENGTH': 0.,
            'WATER_WAVE_SPEED': 1, 'WATER_TEMPORAL': 1, 'BLOOM_STRENGTH': 0.}


def captures(opts):
    return tuple(glsl.configure(glsl.expand(gpu.SHADERS / ('gbuffers_water.' + ext)), opts)
                 for ext in ('vsh', 'fsh'))


def fixture(r, opts, expected, scene=None):
    """Only change light and evidence. Preserve the native interface and depth."""
    cam, day, blocked, groups = test.fixture(r, opts, scene)
    pair = r.face_programs[opts['WATER_IMPACT_RIPPLES']]
    require(tuple(p.read_text('utf8') for p in pair) == expected, 'Unexpected capture source')
    variants = {'day': day}

    def transform(src, stem, op):
        data = src.read_bytes()
        require(len(data) == N * PIXEL.size, 'Bad fixture buffer')
        out = r.scratch / (stem + '.bin')
        with out.open('xb') as fp:
            fp.write(b''.join(PIXEL.pack(*op(p)) for p in PIXEL.iter_unpack(data)))
        return out

    night = day.copy()
    for key in ('colortex0', 'colortex5'):
        night[key] = transform(day[key], 'night-' + key,
                               lambda p: (*[a*b for a, b in zip(p, NIGHT)], p[3]))
    variants['night'] = night
    variants['untagged'] = dict(night, colortex8=blocked)
    # The dark case rejects unlit foam. The lamp retains visible foam but
    # isolates its emission gate at zero local skylight in an open dimension.
    if not opts['WATER_IMPACT_RIPPLES']:
        for kind, lamp in (('dark', 0.), ('lamp', .4)):
            owner = transform(day['colortex8'], kind + '-owner',
                              lambda p: (p[0], lamp, 0., p[3]) if round(p[0]*255)==1 else p)
            variants[kind] = dict(night, colortex8=owner)
    return cam, variants, groups


def lighting(cam, frame, kind):
    u = test.uniforms(cam, frame)
    if kind != 'day':
        u.update(sunPosition=('f3', tuple(-v for v in u['shadowLightPosition'][1])),
                 fogColor=('f3', FOG), moonPhase=('i1', (0,)))
    eye = {'dark': (0, 0), 'lamp': (96, 0)}.get(kind, (0, 240))
    u['eyeBrightnessSmooth'] = ('i2', eye)
    return u


def sample(r, label, stage, textures, u):
    targets = test.draw(r, label, stage, textures, u)
    data = targets[0].read_bytes()
    require(len(data) == N * PIXEL.size, 'Bad scene readback')
    rgba = list(PIXEL.iter_unpack(data))
    require(all(math.isfinite(c) for p in rgba for c in p), 'Non-finite scene')
    marker = [p[0] for p in test.pixels(targets[9], range(N))] if 9 in targets else None
    if marker is not None:
        require(all(v in (0., 1.) for v in marker), 'Bad impact mask')
    return rgba, marker, sha256(data).hexdigest()


def compare(name, before, after, groups, active):
    """All statistics precede display mapping and include unchanged samples."""
    a, mask, ha = before
    b, new_mask, hb = after
    require(mask == new_mask, 'Impact mask changed in ' + name)
    require(all(p[3] == q[3] for p, q in zip(a, b)), 'Alpha changed in ' + name)
    changed = [i for i in range(N) if a[i] != b[i]]
    if active:
        require(mask and all(mask[i] == 1. for i in changed), 'Light outside contact in ' + name)
    else:
        require(not changed, 'Unexpected light in control ' + name)
    dy = [luma(q) - luma(p) for p, q in zip(a, b)]
    require(min(dy) >= -.0001, 'Negative emission in ' + name)
    areas = {}
    for key, ids in groups.items():
        y0 = statistics.fmean(luma(a[i]) for i in ids)
        y1 = statistics.fmean(luma(b[i]) for i in ids)
        rgb = [statistics.fmean(b[i][j] - a[i][j] for i in ids) for j in range(3)]
        n = sum(dy[i] > .0001 for i in ids)
        if active and key in ('lip', 'inner'):
            require(n > 20 and y1 > y0 + .0001 and rgb[2] > rgb[1] > rgb[0],
                    'Expected blue-green contact emission in ' + name + '/' + key)
        if key in ('outer', 'distant'):
            require(all(a[i] == b[i] for i in ids), 'Light reached ' + key)
        areas[key] = dict(samples=len(ids), brighter_over_0_0001=n, mean_y_before=y0,
                          mean_y_after=y1, mean_delta_y=y1-y0, mean_delta_rgb=rgb,
                          peak_delta_y=max(dy[i] for i in ids))
    return dict(baseline_sha256=ha, candidate_sha256=hb, changed_pixels=len(changed),
                marked_pixels=None if mask is None else int(sum(mask)), min_delta_y=min(dy),
                max_delta_y=max(dy), regions=areas), dy


def display(color):
    def srgb(x):
        x = max(0., x)
        v = x / (1. + x)
        return round(255 * (12.92*v if v <= .0031308 else 1.055*v**(1./2.4)-.055))
    return bytes(srgb(c) for c in color[:3])


def plate(path, panels, report, lip_y):
    """Top row is the highest GL y. All RGB panels use identical transfer."""
    width, height = 1690, 1008
    bg, ink, mint, muted = (10, 22, 37), (240, 248, 252), (89, 236, 207), (165, 195, 211)
    labels = []

    def text(x, y, size, s, color=ink, zh=False):
        labels.append((x, y, size, 400 if zh else 600, color, s,
                       'Microsoft YaHei UI' if zh else 'Segoe UI'))

    text(30, 18, 17, 'A U R O R A    /    W A T E R    L A B', mint)
    text(29, 44, 37, 'Light where the waterfall lands')
    text(616, 51, 27, '瀑布落点的夜光', mint, True)
    text(30, 103, 19, 'Synthetic pool  /  fixed camera  /  2x crop  /  composite1 before bloom', muted)
    text(887, 101, 19, '合成测试池   ·   固定机位   ·   原始像素放大两倍   ·   未加泛光', muted, True)
    left, top, gap = 188, 190, 173
    columns = (left, left+494, left+988)
    for x, en, cn in zip(columns, ('Baseline', 'Candidate', 'Added RGB'), ('原版', '新版', '新增亮度分量')):
        text(x, 149, 22, en)
        text(x+167, 150, 19, cn, mint, True)
    rows = (('day', 'Day', '日间'), ('night_a', 'Night A', '夜间  17.00 秒'),
            ('night_b', 'Night B', '夜间  17.25 秒'), ('ripple_night_a', 'A + ripples', '夜间 A 加涟漪'))
    for k, (key, en, cn) in enumerate(rows):
        y = top + k*gap
        delta = report['cases'][key]['regions']['lip']['mean_delta_y']
        text(30, y+21, 22, en)
        text(30, y+58, 17, cn, muted, True)
        text(30, y+94, 16, f'dY  {delta:+.4f}', mint)
    text(30, 895, 19, 'All panels use x / (1 + x) then sRGB. Added RGB uses positive channel differences. '
         'dY is the mean linear luminance change along the lip.', muted)
    text(30, 931, 19, '三列按通道使用相同映射。右列先取两版线性 RGB 的正差，再映射显示。'
         'dY 表示入水边缘一行采样点的平均线性亮度变化。', muted, True)
    canvas = typeset(width, height, labels, bg)
    require(all(row[-24:] == bytes(bg)*8 for row in canvas), 'Caption clipped')
    require(38 <= lip_y < H-34, 'Unexpected lip row')
    for k, (name, _, _) in enumerate(rows):
        a, b = panels[name]
        for row in range(72):
            start = (lip_y+33-row)*W + 40
            pairs = list(zip(a[start:start+240], b[start:start+240]))
            delta = [tuple(y-x for x, y in zip(p, q)) for p, q in pairs]
            for x, colors in zip(columns, (a[start:start+240], b[start:start+240], delta)):
                strip = b''.join(display(p)*2 for p in colors)
                y = top + k*gap + 2*row
                canvas[y][3*x:3*x+len(strip)] = strip
                canvas[y+1][3*x:3*x+len(strip)] = strip
    png(path, [list(zip(row[::3], row[1::3], row[2::3])) for row in canvas])


def run(r, roots, digests, report, want_plate):
    panels = {}
    lip_y = None
    for ripple in (0, 1):
        opts = settings(ripple)
        sources = {}
        for label, root in roots.items():
            require(bind(root) == digests[label], 'Shader changed before capture')
            sources[label] = captures(opts)
        require(sources['baseline'] == sources['candidate'], 'Cannot reuse different water captures')
        capture = sources['candidate']
        report['capture_sha256'][str(ripple)] = sha256('\0'.join(capture).encode()).hexdigest()
        local = copy.copy(r)
        local.scratch = r.scratch / ('ripple-' + str(ripple))
        local.scratch.mkdir()
        cam, variants, groups = fixture(local, opts, capture)
        require(r.gl is None or r.gl == local.gl, 'Capture driver changed')
        r.gl = local.gl
        rows = set(i//W for i in groups['lip'])
        require(len(rows) == 1 and lip_y in (None, min(rows)), 'Unexpected lip region')
        lip_y = min(rows)
        cases = COMMON if ripple else COMMON + CONTROLS
        programs = {}
        for label, root in roots.items():
            require(bind(root) == digests[label], 'Shader changed during comparison')
            for speed, glow in sorted({row[3:] for row in cases}):
                config = dict(opts, WATER_WAVE_SPEED=speed, WATER_BIOLUMINESCENCE=glow)
                stage = test.program(r, 'composite1', config)
                require(stage[1] == ((0, 9) if speed else (0,)), 'Unexpected impact routing')
                programs[label, speed, glow] = stage
        for key, frame, kind, speed, glow in cases:
            name = ('ripple_' if ripple else '') + key
            u = lighting(cam, frame, kind)
            pair = [sample(r, name + '-' + label, programs[label, speed, glow], variants[kind], u)
                    for label in ('baseline', 'candidate')]
            result, dy = compare(name, *pair, groups, key in ('night_a', 'night_b'))
            report['cases'][name] = dict(result, seconds=17.+frame/60., texture=kind,
                                          ripples=ripple, speed=speed, glow=glow)
            if key == 'night_a':
                initial = dy
            elif key == 'night_b':
                motion = statistics.fmean(abs(dy[i]-initial[i]) for i in groups['inner'])
                require(motion > .0001, 'Stationary light in ' + name)
                report['cases'][name]['mean_abs_inner_delta_y_change'] = motion
            if want_plate and name in ('day','night_a','night_b','ripple_night_a'):
                panels[name] = (pair[0][0], pair[1][0])
            print(name, result['changed_pixels'], result['regions']['lip']['mean_delta_y'], flush=True)
    for key in ('baseline_sha256', 'candidate_sha256'):
        require(report['cases']['frozen_a'][key] == report['cases']['frozen_b'][key], 'Frozen scene moved')
    report['gl'] = r.gl
    return panels, lip_y


def angles(r, roots):
    """Rebuild both depth and ownership at each camera. No frame reprojection."""
    opts = settings(1)
    stages, sources = [], []
    for root in roots.values():
        bind(root)
        sources.append(captures(opts))
        stages.append(test.program(r, 'composite1', opts))
    require(sources[0] == sources[1], 'Geometry shader changed across revisions')
    distance = 1.6 / math.sin(math.radians(25.))
    rows = {}
    for key, pitch, yaw, glass, bottom in (
            ('low', 14, 0, '', .001), ('left', 27, -32, '', .001),
            ('right', 27, 32, '', .001), ('high', 58, 0, '', .001),
            ('glass_front', 27, 0, 'front', .001), ('glass_back', 27, 0, 'behind', .001),
            ('gap', 27, 0, '', .30)):
        elev, side = math.radians(pitch), math.radians(yaw)
        reach = distance * math.cos(elev)
        eye = (.018+reach*math.sin(side), distance*math.sin(elev), .15+reach*math.cos(side))
        scene = test.bank.imp.Scene(key, eye=eye, packed=True, bottom=bottom, glass=glass, sheet_z=-.001)
        local = copy.copy(r)
        local.scratch = r.scratch / key
        local.scratch.mkdir()
        cam, variants, groups = fixture(local, opts, sources[1], scene)
        u = lighting(cam, 0, 'night')
        shots = [sample(local, key+'-'+str(i), s, variants['night'], u) for i,s in enumerate(stages)]
        require(r.gl in (None, local.gl), 'Driver changed')
        r.gl = local.gl
        (a, mask, old), (b, marked, new) = shots
        require(mask == marked and all(p[3] == q[3] for p,q in zip(a,b)), 'Mask or alpha changed')
        changed = [i for i in range(N) if a[i]!=b[i]]
        require(all(mask[i] == 1. for i in changed), 'Emission outside verified contact')
        require(all(b[k]==a[k] for area in ('outer','distant') for k in groups[area]),
                'Emission escaped to the outer pool')
        active = not glass and bottom < .01
        if active:
            require(len(changed)>100 and len(groups['inner'])>100, 'Missing contact at '+key)
        else:
            require(not changed and not any(mask), 'Unverified contact at '+key)
        peak = max((luma(b[k])-luma(a[k]) for k in changed), default=0.)
        rows[key] = dict(pitch=pitch, yaw=yaw, glass=glass, bottom=bottom,
                         marked_pixels=int(sum(mask)), changed_pixels=len(changed), peak_added_y=peak,
                         outer_samples=len(groups['outer']), distant_samples=len(groups['distant']),
                         baseline_sha256=old, candidate_sha256=new)
        print(key,len(changed),peak,flush=True)
    return rows


def main(sequence=gpu.Runner):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', required=True, type=Path)
    p.add_argument('--shaders', default=gpu.SHADERS, type=Path)
    p.add_argument('--report', required=True, type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--plate', type=Path)
    group.add_argument('--angles', action='store_true', help='Check camera angles, glass order and a suspended sheet')
    p.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args = p.parse_args()
    roots = dict(baseline=args.baseline.resolve(strict=True), candidate=args.shaders.resolve(strict=True))
    outputs = [v.resolve() for v in (args.report, args.plate) if v]
    require(len(set(outputs)) == len(outputs) and all(not o.exists() and o.parent.is_dir()
            and all(root not in o.parents for root in roots.values()) for o in outputs),
            'Use new output paths outside both shader trees')
    require((W, H) == (320, 192), 'Unexpected viewport')
    digests = {label: bind(root) for label, root in roots.items()}
    report = dict(ok=True, shader_sha256=digests, viewport=[W, H], capture_sha256={},
                  cases={}, options=settings(0), night_rgb_scale=NIGHT, night_fog=FOG,
                  scope='Native fixed-camera synthetic waterfall. One shared packed water capture per ripple '
                        'setting. Composite1 only. No temporal resolve, bloom, final, game or performance test.',
                  injection='Night scales colortex0/5 RGB, reverses the sun and retains the shadow light. '
                            'Untagged invalidates sheet evidence only. Dark and lamp set receiving water '
                            'block/sky to 0/0 and 0.4/0. No geometry change.',
                  metric='Linear RGBA16F output. Y = dot(RGB,[0.2126,0.7152,0.0722]). '
                         'Changes are candidate minus baseline, averaged over all pixels of each region.')
    with tempfile.TemporaryDirectory(dir=outputs[0].parent, prefix='moon-') as tmp:
        r = sequence(Path(tmp), args.cxx)
        if args.angles:
            cases = angles(r, roots)
            report = dict(ok=True, shader_sha256=digests, gl=r.gl, cases=cases, viewport=[W,H],
                          scope=angles.__doc__, options=settings(1), night_rgb_scale=NIGHT, night_fog=FOG)
        else:
            panels, lip_y = run(r, roots, digests, report, bool(args.plate))
    require(digests == {label: bind(root) for label, root in roots.items()}, 'Shader tree changed')
    if args.plate:
        plate(outputs[1], panels, report, lip_y)
        report['plate_sha256'] = sha256(outputs[1].read_bytes()).hexdigest()
        report['display'] = 'Per-channel x=max(0, RGB) or max(0, candidate-baseline), then sRGB(x/(1+x)).'
    with outputs[0].open('x', encoding='utf8', newline='\n') as out:
        out.write(json.dumps(report, indent=2, allow_nan=False)+'\n')


if __name__ == '__main__':
    main()
