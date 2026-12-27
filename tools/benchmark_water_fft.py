"""Time the three per-frame spectral dispatches, optionally against another shader tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tempfile

import compile_glsl as glsl
import validate_gpu as gpu
from compile_glsl import ROOT, SHADERS, configure, expand
from validate_gpu import require, write_text
from validate_gpu_water_fft import OPTIONS


SCOPE = ('OpenGL timer queries for the row, column and final moment/swell dispatches, '
         'including barriers. Six warm-ups per batch. No setup, compilation, transfer, '
         'geometry, optical resolve or game timing.')


def prepare(directory, shaders):
    glsl.SHADERS = gpu.SHADERS = shaders.resolve(strict=True)
    expand.cache_clear()
    directory.mkdir()
    paths = []
    inputs = [ROOT/'tools/gpu_fft_dynamics_harness.cpp', ROOT/'tools/gpu_harness.cpp']
    for name in ('setup', 'begin', 'begin1', 'begin2'):
        source = shaders/(name+'.csh')
        path = directory/(name+'.comp')
        write_text(path, configure(expand(source), OPTIONS))
        paths.append(path)
        inputs.append(source)
    hashes = {p.parent.name+'/'+p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    return paths, hashes, gpu.shader_digest()


def measure(executable, inputs, env):
    paths, source_hashes, digest = inputs
    command = [str(executable), '--time', *map(str, paths), '17.5']
    completed = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               encoding='utf-8', timeout=90, env=env)
    require(completed.returncode == 0 and not completed.stderr.strip(), completed.stderr+completed.stdout)
    payload = json.loads(completed.stdout)
    swell = 'waterFftOutput' in paths[-1].read_text(encoding='utf-8')
    layout = (192, 3, 67, 592992) if swell else (128, 2, 2, 526400)
    measured = tuple(payload[k] for k in ('field_width','moment_width','begin2_groups','image_bytes'))
    require(payload['ok'] and measured == layout, 'Unexpected spectral timer layout '+str(measured))
    require(payload['peak_bound_images'] == 5 and payload['shared_bytes_per_fft_group'] == 1536,
            'Unexpected spectral compute resource budget')
    values = payload['elapsed_nanoseconds']
    require(len(values) == 25 and all(v > 0 for v in values), 'Incomplete GPU timer queries')
    payload.update(median_ms=median(values)/1e6, p95_ms=sorted(values)[23]/1e6,
                   warmup_frames=6, timed_frames=25, shader_sha256=digest,
                   source_sha256=source_hashes, scope=SCOPE)
    return payload


def compare(executable, variants, env):
    # Reverse the outer slots of each four-batch sequence to balance drift.
    runs = []
    for name in ('baseline','candidate','candidate','baseline',
                 'candidate','baseline','baseline','candidate'):
        batch = measure(executable, variants[name], env)
        if runs:
            require(batch['gl'] == runs[0]['gl'], 'Driver changed between batches')
        batch['version'] = name
        runs.append(batch)
    result = dict(ok=True, shader_sha256=variants['candidate'][2],
                  baseline_sha256=variants['baseline'][2], gl=runs[0]['gl'], scope=SCOPE,
                  batches=[{k: b[k] for k in ('version','median_ms','elapsed_nanoseconds')} for b in runs])
    for name in variants:
        samples = sorted(t for b in runs if b['version'] == name for t in b['elapsed_nanoseconds'])
        require(len(samples) == 100, 'Incomplete timing matrix')
        sample = next(b for b in runs if b['version'] == name)
        summary = {k: sample[k] for k in ('image_bytes','field_width','moment_width','begin2_groups',
                                         'peak_bound_images','shared_bytes_per_fft_group','source_sha256')}
        summary.update(median_ms=median(samples)/1e6, p95_ms=samples[94]/1e6, timed_frames=len(samples))
        result[name] = summary
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--baseline', type=Path, help='Optional archived shaders folder for a paired comparison')
    parser.add_argument('--exclusive-window', action='store_true')
    parser.add_argument('--cxx', default=shutil.which('g++') or 'g++')
    args = parser.parse_args()
    output = args.report.resolve()
    require(ROOT.resolve() in output.parents and not output.exists(), 'Choose a fresh project report')
    if args.baseline:
        require(args.baseline.resolve() != SHADERS.resolve(), 'Select a separate baseline')
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.m6-cost-') as directory:
        scratch = Path(directory)
        env = dict(os.environ, TMP=directory, TEMP=directory, TMPDIR=directory)
        executable = scratch/'fft-timer.exe'
        build = subprocess.run([args.cxx, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Wpedantic',
                                '-static', str(ROOT/'tools/gpu_fft_dynamics_harness.cpp'),
                                '-lopengl32', '-lgdi32', '-luser32', '-o', str(executable)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
                               timeout=120, env=env)
        require(build.returncode == 0 and not build.stdout.strip(), 'Timer build diagnostic: '+build.stdout)
        variants = {}
        if args.baseline:
            variants['baseline'] = prepare(scratch/'baseline', args.baseline)
        variants['candidate'] = prepare(scratch/'candidate', SHADERS)
        if args.baseline:
            report = compare(executable, variants, env)
        else:
            report = measure(executable, variants['candidate'], env)
        report['coordinated_exclusive_gpu_window'] = args.exclusive_window
        require(gpu.shader_digest() == report['shader_sha256'], 'Shaders changed during timing')
        write_text(output, json.dumps(report, indent=2, allow_nan=False)+'\n')
        for name in variants:
            summary = report[name] if args.baseline else report
            print('PASS FFT {} median {:.6f} ms, p95 {:.6f} ms'.format(
                name, summary['median_ms'], summary['p95_ms']))


if __name__ == '__main__':
    main()
