"""Measure reflected sky emission in the water optical resolve on an open shore."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import struct
import tempfile

from benchmark_water_coastal import add_bank
from benchmark_water_refraction import compare_files, setup
from compile_glsl import ROOT, SHADERS, expand
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_water_transport import FORMATS


def write_wave_normals(path, width, height, projection, up):
    """Two sinusoidal slopes on the authored horizontal water interface (world metres)."""
    cosine, sine = up[1:]
    texel = struct.Struct('<4f')
    with path.open('r+b') as stream:
        for y in range(height):
            row_start = stream.tell()
            row = bytearray(stream.read(width * texel.size))
            ray_y = (2. * (y + .5) / height - 1.) / projection[5]
            distance = 4. / (sine - cosine * ray_y)
            world_z = distance * (-sine * ray_y - cosine)
            for x in range(width // 8, width):
                ray_x = (2. * (x + .5) / width - 1.) / projection[0]
                world_x = distance * ray_x
                # Height = .035 sin(2π x / 1.20) + .050 sin(2π z / 2.20).
                nx = -.035 * math.tau / 1.20 * math.cos(math.tau * world_x / 1.20)
                nz = -.050 * math.tau / 2.20 * math.cos(math.tau * world_z / 2.20)
                inv_length = 1. / math.sqrt(1. + nx*nx + nz*nz)
                depth = texel.unpack_from(row, x * texel.size)[3]
                texel.pack_into(row, x * texel.size, nx * inv_length,
                                (cosine - sine * nz) * inv_length, (sine + cosine * nz) * inv_length, depth)
            stream.seek(row_start)
            stream.write(row)


def measure(runner, folder, width, height, angular_filter=False, candidate_helper=None, sky_glow=False):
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
                   WATER_FOAM=0, WATER_CELESTIAL_GLINT=0, CELESTIAL_GLOW=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    variable = 'WATER_AURORA_FILTER' if angular_filter else 'WATER_AURORA_REFLECTION'
    if sky_glow:
        variable = 'CELESTIAL_GLOW'
        options.update(WATER_AURORA_REFLECTION=0, WATER_REFLECTION_STRENGTH=.35)
    if angular_filter:
        options['WATER_AURORA_REFLECTION'] = 1
    if candidate_helper is None:
        programs = [runner.pair('composite1', {**options, variable: setting}) for setting in (0, 1)]
    else:
        options['WATER_AURORA_FILTER'] = 1
        source = expand(SHADERS/'composite1.fsh')
        original = (SHADERS/'lib/water_ribbon_filter.glsl').read_text(encoding='utf8')
        require(source.count(original)==1, 'Cannot isolate the production filter for A/B')
        alternative = source.replace(original, candidate_helper)
        programs = [runner.pair('composite1', options, wrapper=variant) for variant in (source, alternative)]
    results = {}
    cases = [('night', -1.), ('day', 1.)]
    if angular_filter:
        cases = [('flat_night', -1.), ('wave_night', -1.), ('wave_day', 1.)]
    if sky_glow:
        cases = [('clear_sun', 1.), ('full_moon', -1.), ('overcast', 1.)]
        write_wave_normals(textures['colortex7'], width, height, values['gbufferProjection'][1], up)
        # Mirror the center camera ray about the flat interface before adding the waves.
        body = tuple(2. * up[2] * value - float(axis == 2) for axis, value in enumerate(up))
    for period, sign in cases:
        if period == 'wave_night':
            write_wave_normals(textures['colortex7'], width, height, values['gbufferProjection'][1], up)
        values['sunPosition'] = ('f3', tuple(sign * v for v in up))
        if sky_glow:
            values['sunPosition'] = ('f3', tuple(sign * v for v in body))
            values['moonPosition'] = ('f3', tuple(-sign * v for v in body))
            values['moonPhase'] = ('i1', (0,))
            values['rainStrength'] = ('f1', (float(period == 'overcast'),))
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
        expected_change = candidate_helper is None and period in ('night', 'wave_night', 'clear_sun', 'full_moon')
        require(proof['changed_rgb_pixels'] > 1000 if expected_change else proof['changed_rgb_pixels'] == 0,
                f'Unexpected {variable} influence in {period}: {proof}')
        difference = statistics.mean(medians[1]) - statistics.mean(medians[0])
        results[period] = dict(ordered_runs=samples, difference_of_mean_run_medians_ms=difference, pixels=proof)
        print(period, 'off/on run medians (ms)', medians, 'changed pixels', proof['changed_rgb_pixels'], flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--sky-glow', action='store_true', help='Compare reflected sun and moon halos at default strength')
    modes.add_argument('--angular-filter', action='store_true', help='Compare pixel-footprint filtering with point sampling')
    parser.add_argument('--candidate-helper', type=Path, help='Compare a numerically equivalent filter GLSL file against the checked-out implementation')
    parser.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args = parser.parse_args()
    output = (ROOT / args.report).resolve()
    require(ROOT in output.parents and not output.exists(), 'Choose a fresh report in the checkout')
    require(args.candidate_helper is None or args.angular_filter, 'Helper comparison requires --angular-filter')
    candidate = args.candidate_helper.read_text(encoding='utf8') if args.candidate_helper else None
    before = shader_digest()
    width, height = 1280, 720
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix='aurora-ribbon-timing-') as scratch:
        folder = Path(scratch)
        runner = Runner(folder, args.cxx)
        results = measure(runner, folder, width, height, args.angular_filter, candidate, args.sky_glow)
    require(before == shader_digest(), 'Shader sources changed during measurement')
    report = dict(ok=True, shader_sha256=before, gl=runner.gl, size=[width,height], water_fraction=.875,
                  results=results, warmup_per_run=6, measured_draws_per_run=25,
                  scope='Native composite1 only. Analytic open-sky fallback, 42-degree flat water, reflection '
                        'strength 1, 12.5% bank. Geometry inputs supplied. SSR tracing, FFT, foam, glints and '
                        'postprocessing excluded. Separate GPU query runs in off/on/on/off order, no FPS inference.')
    if args.sky_glow:
        report.update(compared_option='CELESTIAL_GLOW', scope='Isolated native composite1 with 87.5% water, '
                      'two wave slopes, default reflection strength 0.35. Fixed 42-degree camera, '
                      'no SSR, ribbons, surface glints, fog or postprocessing. Shared GPU.')
    if args.angular_filter:
        report.update(compared_option='WATER_AURORA_FILTER', scope='Point versus filtered reflected aurora. '
                      'Native composite1, 87.5% water, flat and two sinusoidal normal fields, reflection strength 1. '
                      'SSR tracing, FFT dispatch, glints, foam, bloom and Minecraft excluded. Shared GPU.')
    if candidate is not None:
        report.update(compared_option='filter implementation', candidate_helper_sha256=hashlib.sha256(candidate.encode()).hexdigest(),
                      scope='Same active filter setting with two GLSL implementations of its footprint. Native composite1 at 720p. '
                            'Off labels select the checkout, on labels select the supplied candidate. Exact RGBA required. Shared GPU.')
    with output.open('x', encoding='utf8') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write('\n')


if __name__ == '__main__':
    main()
