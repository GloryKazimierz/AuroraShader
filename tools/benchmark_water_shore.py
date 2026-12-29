"""Compare native composite1 timings on the same open-water and dry-bank inputs.

Run with -B --baseline <old/shaders> [--shaders <new/shaders>] --report <new.json>.
The report directory also hosts the temporary harness and all readbacks.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
from statistics import median
import tempfile

import compile_glsl as glsl
import validate_gpu as gpu
import validate_gpu_water_transport as transport
from benchmark_fft_lake_pan import Timer
from validate_gpu import require

WIDTH, HEIGHT, BANK = 256, 144, 32
OPTIONS = dict(transport.BASE_OPTIONS, WATER_WAVES=0, WATER_IMPACT_FOAM=0,
               WATER_IMPACT_RIPPLES=0, WATER_BIOLUMINESCENCE=0, SHADOWS_ENABLED=False,
               WATER_REFRACTION=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True)


def bind(tree):
    gpu.SHADERS = glsl.SHADERS = tree
    glsl.expand.cache_clear()
    return gpu.shader_digest()


def fixture(bank):
    scene = transport.slab_scene(WIDTH, HEIGHT, depth=2., pitch=55.)
    scene['uniforms'].append(('frameTimeCounter', 'f1', (17.,)))
    # Two full-height dry banks meet the water at the same elevation.
    images = scene['textures']
    for y in range(HEIGHT):
        for i in range(bank):
            for x in (i, WIDTH-1-i):
                z = images['depthtex0'][y][x]
                images['colortex6'][y][x] = images['depthtex1'][y][x] = z
                images['colortex7'][y][x] = images['colortex8'][y][x] = (0.,)*4
                images['colortex5'][y][x] = (.28, .19, .08, 1.)
                images['colortex0'][y][x] = (.28, .19, .08, .5)
    return scene


def check(scene, bank, off, on, waves):
    changed = [0, 0]
    for y in range(HEIGHT):
        for x in range(WIDTH):
            p, q = off[y][x], on[y][x]
            require(all(map(math.isfinite, p+q)), 'Nonfinite composite1 output')
            require(p[3] == q[3] == scene['textures']['colortex0'][y][x][3], 'Alpha changed')
            if min(x, WIDTH-1-x) < bank:
                require(p == q, 'Foam changed a dry bank')
            elif max(abs(a-b) for a, b in zip(p[:3], q[:3])) > 1e-6:
                changed[int(x >= WIDTH//2)] += 1
    if bank:
        require(min(changed) > HEIGHT, 'Expected visible foam along both banks')
    elif not waves:
        require(on == off, 'Foam appeared on flat open water')
    else:
        require(sum(changed) > 0, 'No independent crest foam in the open-water control')
    return dict(changed_water_pixels=sum(changed), changed_per_half=changed,
                alpha_exact=True, finite=True, land_unchanged=True)


def measure(runner, draws, start):
    batches = []
    for i, version in enumerate(('baseline', 'candidate', 'candidate', 'baseline')):
        times = runner.measure(*draws[version], start+i)
        batches.append(dict(version=version, gpu_ns=times, median_us=median(times)/1000))
    summary = {}
    for version in draws:
        ordered = sorted(v for b in batches if b['version'] == version for v in b['gpu_ns'])
        summary[version] = dict(median_us=median(ordered)/1000, p10_us=ordered[4]/1000,
                                p90_us=ordered[44]/1000)
    delta = summary['candidate']['median_us'] - summary['baseline']['median_us']
    return dict(summary=summary, median_delta_us=delta, batches=batches,
                timed_readbacks_match=True)


def run(runner, trees, waves=False):
    opts = dict(OPTIONS)
    if waves:
        opts.update(WATER_WAVES=1, WATER_WAVE_SPEED=1, WATER_WAVE_STRENGTH=.6, WATER_FFT=0)
    hashes = {name: bind(path) for name, path in trees.items()}
    require(hashes['baseline'] != hashes['candidate'], 'Choose distinct shader sources')
    scenes = {}
    for name, bank in (('open', 0), ('banks', BANK)):
        scene = fixture(bank)
        checks, draws = {}, {'on': {}, 'off': {}}
        for version, tree in trees.items():
            require(bind(tree) == hashes[version], 'Shader source changed')
            runner.draws = []
            off, on = [transport.render_resolve(runner, scene, dict(opts, WATER_FOAM=mode),
                                                label=name+' '+version) for mode in (0, 1)]
            require(len(runner.draws) == 2, 'Expected two composite1 draws')
            draws['off'][version], draws['on'][version] = runner.draws
            checks[version] = check(scene, bank, off, on, waves)
            checks[version]['readback_sha256'] = {
                mode: hashlib.sha256(pair[version][1].read_bytes()).hexdigest()
                for mode, pair in draws.items()}
        before, after = (checks[v]['readback_sha256'] for v in ('baseline', 'candidate'))
        require(before['off'] == after['off'], 'Foam-disabled readbacks differ')
        same = before['on'] == after['on']
        require(same == (bank == 0), 'Expected a difference only at the shoreline')
        start = 8*len(scenes)
        scenes[name] = dict(bank_width_per_side_px=bank, checks=checks, off_identical=True,
                            on_identical=same,
                            foam_on=measure(runner, draws['on'], start),
                            foam_off=measure(runner, draws['off'], start+4))
    require(hashes == {name: bind(path) for name, path in trees.items()}, 'Shader source changed')
    return dict(ok=True, gl=runner.gl, shader_sha256=hashes, crop=[WIDTH, HEIGHT],
                pitch_deg=55., depth_m=2., time_s=17., options=opts, scenes=scenes,
                warmups_per_batch=6, queries_per_batch=25,
                scope='GL_TIME_ELAPSED for complete composite1 draws with WATER_FOAM=1 and 0. '
                      'Shared GPU, separate contexts, synthetic plane, no SSR. '
                      'Excludes compilation, transfers and all other passes. No game FPS estimate.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--shaders', type=Path, default=glsl.SHADERS)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default=shutil.which('g++') or 'g++')
    parser.add_argument('--waves', action='store_true', help='Use animated six-mode waves and crest foam')
    args = parser.parse_args()
    trees = dict(baseline=args.baseline.resolve(), candidate=args.shaders.resolve())
    path = args.report.resolve()
    require(all((t/'composite1.fsh').is_file() for t in trees.values()), 'Missing shader tree')
    require(not path.exists() and not any(t in path.parents for t in trees.values()),
            'Choose a fresh report outside the shader trees')
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='shore-cost-') as folder:
        result = run(Timer(Path(folder), args.cxx), trees, args.waves)
    gpu.write_text(path, json.dumps(result, indent=2, allow_nan=False)+'\n')
    for name, row in result['scenes'].items():
        for mode in ('foam_on', 'foam_off'):
            print(name, mode, row[mode]['summary'])


if __name__ == '__main__':
    main()
