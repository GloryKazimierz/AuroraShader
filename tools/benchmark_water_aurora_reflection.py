"""Measure the sky-ribbon addition to the water optical resolve on an open shore."""
import argparse
import json
import math
from pathlib import Path
import statistics
import tempfile

from benchmark_water_coastal import add_bank
from benchmark_water_refraction import compare_files, setup
from compile_glsl import ROOT
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_water_transport import FORMATS


def measure(runner, folder, width, height):
    # The same visible interface, receiver, water mask and camera in every draw.
    uniforms, textures = setup(folder, width, height, depth=1.5, pitch=42.)
    add_bank(textures, width, height)
    texture_lines = []
    for name, file in textures.items():
        if name == 'colortex1':
            continue  # This experiment has no caustics receiver.
        fmt = 'RGBA16F' if name == 'colortex0' else FORMATS[name]
        texture_lines.append(f'texture {quote(name)} {width} {height} {fmt} {quote(file)}')
    values = {name: (kind, components) for name, kind, components in uniforms}
    values['frameTimeCounter'] = ('f1', (17.,))
    up = values['upPosition'][1]
    options = dict(WATER_OPTICS=1, WATER_STYLE=1, AURORA_ENABLED=1, FOG_ENABLED=0,
                   WATER_REFLECTION_STRENGTH=1., WATER_SCREEN_REFLECTIONS=0, WATER_REFRACTION=0,
                   WATER_FOAM=0, WATER_CELESTIAL_GLINT=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    programs = [runner.pair('composite1', dict(options, WATER_AURORA_REFLECTION=setting)) for setting in (0, 1)]
    results = {}
    for period, sign in [('night', -1.), ('day', 1.)]:
        values['sunPosition'] = ('f3', tuple(sign * v for v in up))
        uniform_lines = [f'uniform {quote(name)} {kind} ' + ' '.join(map(str,components))
                         for name, (kind, components) in values.items()]
        medians = {0: [], 1: []}
        output = {}
        samples = []
        for run_index, setting in enumerate((0, 1, 1, 0)):
            vertex, fragment = programs[setting]
            manifest = folder / f'{period}-{run_index}.txt'
            image = manifest.with_suffix('.raw')
            write_text(manifest, '\n'.join([f'shaders {quote(vertex)} {quote(fragment)}',
                       f'target {width} {height} RGBA16F {quote(image)}',
                       *texture_lines, *uniform_lines]) + '\n')
            result = runner.call('--time-render', manifest)
            if setting in output:
                require(image.read_bytes() == output[setting].read_bytes(), 'Repeated draws disagree')
            output[setting] = image
            times = [v / 1e6 for v in result['gpu_nanoseconds']]
            require(len(times) == 25 and all(math.isfinite(v) and v > 0 for v in times), 'Invalid timer queries')
            median = statistics.median(times)
            medians[setting].append(median)
            samples.append(dict(enabled=bool(setting), median_ms=median, samples_ms=times))
        proof = compare_files(output[0], output[1], width, height)
        require(proof['max_alpha_difference'] == 0., 'Unexpected alpha difference')
        require((proof['changed_rgb_pixels'] > 1000) if period == 'night' else
                (proof['changed_rgb_pixels'] == 0), 'Unexpected day/night influence')
        difference = statistics.mean(medians[1]) - statistics.mean(medians[0])
        results[period] = dict(ordered_runs=samples, difference_of_mean_run_medians_ms=difference, pixels=proof)
        print(period, 'off/on run medians (ms)', medians, 'changed pixels', proof['changed_rgb_pixels'], flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args = parser.parse_args()
    output = (ROOT / args.report).resolve()
    require(ROOT in output.parents and not output.exists(), 'Choose a fresh report in the checkout')
    before = shader_digest()
    width, height = 1280, 720
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix='aurora-ribbon-timing-') as scratch:
        folder = Path(scratch)
        runner = Runner(folder, args.cxx)
        results = measure(runner, folder, width, height)
    require(before == shader_digest(), 'Shader sources changed during measurement')
    report = dict(ok=True, shader_sha256=before, gl=runner.gl, size=[width,height], water_fraction=.875,
                  results=results, warmup_per_run=6, measured_draws_per_run=25,
                  scope='Native composite1 only. Analytic open-sky fallback, 42-degree flat water, reflection '
                        'strength 1, 12.5% bank. Geometry inputs supplied. SSR tracing, FFT, foam, glints and '
                        'postprocessing excluded. Separate GPU query runs in off/on/on/off order, no FPS inference.')
    with output.open('x', encoding='utf8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')


if __name__ == '__main__':
    main()
