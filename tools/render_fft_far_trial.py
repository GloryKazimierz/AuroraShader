"""Contrast the old lake, the offline 12-pair prototype and the integrated shader.

The offline reference alone combines two runs on the CPU. Production frames
use their own unmodified native graph, water material and glint code.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from compile_glsl import SHADERS, expand
from validate_iris_water_patch import archived_tree
import validate_gpu as gpu
import validate_gpu_fft_lake_pan as lake
from validate_gpu_fft_far_bands import masked_run, inspect_frame

CAMERA = lake.Camera(12., 60., .1, 407)


def prototype(program):
    source = expand(lake.cg.SHADERS/(program+'.fsh'))
    # Modify only the two named functions in the expanded test program. In
    # particular the Jacobian / material transport loop stays at two cascades.
    def edit(name, pairs):
        nonlocal source
        parts = source.split(name)
        for n in range(1, len(parts)):
            body, sep, tail = parts[n].partition('\n}')
            gpu.require(sep, 'Missing end of '+name)
            for old, new in pairs:
                gpu.require(body.count(old) == 1, 'Review the prototype hook: '+old)
                body = body.replace(old, new)
            parts[n] = body+sep+tail
        source = name.join(parts)
        return len(parts) > 1

    weight = 'float weight=1.0-smoothstep(.25,.5,footprint/shortest);'
    window = 'float lowWeight=1.0-smoothstep(.25,.5,footprint*sqrt(10.0)/64.0);'
    capture = edit('bool waterFftGradient(', [
        ('ivec2(128,64)', 'ivec2(192,64)'), ('cascade<2', 'cascade<3'),
        (weight, weight+'\n        '+window+'\n        if(cascade==2) weight=lowWeight-weight;')])
    edit('bool waterFftState(', [('ivec2(2,66)', 'ivec2(3,66)')])
    resolve = edit('float waterFftMissingSlopeVariance(', [
        ('cascade<2', 'cascade<3'),
        ('missing+=moments.x-weight*weight*retained;', window+"""
        if(cascade==2) missing-=(lowWeight*lowWeight-weight*weight)*retained;
        else missing+=moments.x-weight*weight*retained;""")])
    gpu.require(capture if program == 'gbuffers_water' else resolve, 'Inactive prototype')
    return source


class Trial(gpu.Runner):
    band = False

    def pair(self, program, options=None, wrapper=None):
        if self.band and program in ('gbuffers_water', 'composite1'):
            wrapper = prototype(program)
        return super().pair(program, options, wrapper)


def capture(runner, compiler):
    base_commit, old = archived_tree(runner.scratch, '983975e659b16c7329af5b982f3a496951ca3349')
    baseline = old/'shaders'
    fields, times, driver, previous = lake.paired_fields(runner, compiler, baseline, SHADERS)
    band, mask_hash = masked_run(runner, times, driver)
    controls = [inspect_frame(t, a, b) for t, a, b in zip(times, fields['candidate'], band)]
    # Rebuild the earlier two-run experiment from the original 128-wide
    # layout and a separate masked IFFT. Never copy the new third tile here.
    extended = [{k: [row + extra[len(row)//2:len(row)] for row, extra in zip(a[k], b[k])]
                 for k in ('field', 'moments')} for a, b in zip(fields['baseline'], band)]
    frames = {}
    for key, source, data in (('baseline', baseline, fields['baseline']),
                              ('experiment', baseline, extended),
                              ('production', SHADERS, fields['candidate'])):
        lake.bind(source)
        runner.band = key == 'experiment'
        frames[key] = [lake.capture(runner, key+str(j), shift, times[k], data[k], CAMERA)
                       for j, (shift, k) in enumerate(((0, 0), (1, 0), (0, 1)))]
    all_frames = [f for group in frames.values() for f in group]
    scene = [sum((frame['scene'][y] for frame in all_frames), []) for y in range(lake.H)]
    display = runner.render('Shared display', runner.pair('final', dict(BLOOM_ENABLED=0, SCENE_COLOR_MODE=1)),
                            lake.W*len(all_frames), lake.H, [('colortex0', scene, 'RGBA32F')])
    gpu.require(lake.bench.finite_image(display), 'Nonfinite display')
    for i, frame in enumerate(all_frames):
        frame['display'] = [row[i*lake.W:(i+1)*lake.W] for row in display]
    return frames, dict(driver=runner.gl, compute=driver['gl'], mask_hash=mask_hash,
                        field_controls=controls, baseline_commit=base_commit, previous_compute=previous,
                        native_compute=driver, original_tiles_and_displacements_exact=True)


def measurements(frames):
    def compare(a, b):
        return lake.compare(a, b, CAMERA)['distant']

    result = {}
    for key, (start, shifted, later) in frames.items():
        result[key] = dict(pan=compare(start, shifted), motion=compare(start, later))
    result['change'] = compare(frames['baseline'][0], frames['production'][0])
    a, b = result['baseline'], result['production']
    result['vs_prototype'] = []
    for ref, live in zip(frames['experiment'], frames['production']):
        error = lake.compare(ref, live, CAMERA)['all']
        gpu.require(error['depth_ulp']['peak'] == 0, 'Prototype and production depths differ')
        gpu.require(error['normal_mrad']['peak'] < .002 and error['display_codes']['rms'] < .01,
                    'Prototype mismatch: '+str(error))
        result['vs_prototype'].append(error)
    gpu.require(b['pan']['depth_ulp']['peak'] == 0, 'Controlled pan depth changed')
    gpu.require(result['change']['depth_ulp']['peak'] == 0, 'Changed water depth')
    gpu.require(result['change']['pixels'] > 1000, 'Insufficient distant water')
    gpu.require(a['motion']['normal_mrad']['rms'] < .01, 'Archived far band was active')
    gpu.require(b['motion']['normal_mrad']['rms'] > 1., 'Swell failed to move')
    gpu.require(b['pan']['normal_mrad']['rms'] < .01, 'One-row instability returned')
    gpu.require(b['motion']['changed_pixels_after_rounding_to_rgb8'] > 0, 'No visible motion')
    return result


def plate(frames, path):
    scale = 2
    w, h = len(lake.X)*scale, len(lake.Y)*scale
    board = [[(12, 23, 40)]*(w*2+72) for _ in range(75+3*(h+48))]
    def label(x, y, message):
        lake.bench.draw_text(board, x, y, message)
    label(24, 18, 'LONG SWELL   /   NATIVE OPENGL COMPARISON   /   12 M EYE HEIGHT   /   2X CROP   /   NO GAME CAPTURE')
    for i, name in enumerate(('baseline', 'experiment', 'production')):
        top = 75+i*(h+48)
        a, _, b = frames[name]
        for j, frame in enumerate((a, b)):
            left = 24+j*(w+24)
            label(left, top-18, ('BEFORE   /   983975E', 'OFFLINE REFERENCE', 'SINGLE FRAME   /   PRODUCTION')[i]+
                  ('      17.00 S' if j==0 else '      17.25 S'))
            for row, y in enumerate(reversed(lake.Y)):
                pixels = [tuple(round(255*min(1., max(0., c))) for c in frame['display'][y][x][:3])
                          for x in lake.X for _ in range(scale)]
                for k in range(scale):
                    board[top+scale*row+k][left:left+w] = pixels
    label(24, len(board)-20, 'FARTHEST WATER AT TOP   /   SAME EXPOSURE AND SUN   /   TWO RUNS ONLY FOR THE REFERENCE')
    lake.bench.png(path, board)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--plate', type=Path, required=True)
    args = parser.parse_args()
    gpu.require(not args.report.exists() and not args.plate.exists() and
                args.report.resolve() != args.plate.resolve(), 'Choose fresh output paths')
    before = gpu.shader_digest()
    compiler = shutil.which('g++')
    gpu.require(compiler, 'Missing C++ compiler')
    with tempfile.TemporaryDirectory(dir=args.report.resolve().parent, prefix='swell-') as folder:
        runner = Trial(Path(folder), compiler)
        frames, info = capture(runner, compiler)
        metrics = measurements(frames)
        gpu.require(gpu.shader_digest() == before, 'Shaders changed')
        info.update(ok=True, shader_sha256=before, camera=vars(CAMERA), options=lake.OPTIONS,
                    sun_degrees=lake.SUN_DEG, metrics=metrics, scope=__doc__,
                    region='Interior pixels covering >=4.5 m per pixel. Display RGB code range 0..255.')
        plate(frames, args.plate)
        gpu.write_text(args.report, json.dumps(info, indent=2, allow_nan=False)+'\n')
        print('PASS', metrics['production']['motion']['changed_pixels_after_rounding_to_rgb8'])


if __name__ == '__main__':
    main()
