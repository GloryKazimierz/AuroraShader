"""Measure capture and resolve separately on the fixed low-camera FFT lake crop."""
import argparse
import json
from pathlib import Path
import shutil
from statistics import median
import tempfile

import validate_gpu_fft_lake_pan as lake
from compile_glsl import ROOT, SHADERS
from validate_gpu import Runner, require, quote, write_text


class Timer(Runner):
    def render(self, *args, **kwargs):
        pixels = super().render(*args, **kwargs)
        self.draws.append((self.last_manifest, self.last_output))
        return pixels

    def measure(self, spec, image, index):
        manifest = self.scratch / f'draw-{index}.txt'
        target = manifest.with_suffix('.raw')
        source = spec.read_text(encoding='utf8')
        require(source.count(quote(image)) == 1, 'Missing per-draw readback')
        write_text(manifest, source.replace(quote(image), quote(target)))
        times = self.call('--time-render', manifest)['gpu_nanoseconds']
        require(len(times) == 25 and all(0 < v < 1e9 for v in times), 'Timer query failed')
        suffixes = ('', '.slot1', '.slot2') if 'capture_all' in source else ('',)
        for suffix in suffixes:
            require(Path(str(image)+suffix).read_bytes() == Path(str(target)+suffix).read_bytes(),
                    'Timed draw disagrees with ordinary readback')
        return times


def elapsed(runner, baseline, cxx):
    before = lake.bind(baseline)
    programs = lake.compute_sources()
    after = lake.bind(SHADERS)
    require(before != after and programs == lake.compute_sources(), 'Expected a graphics-only change')
    fields, times, _ = lake.gallery.native_frames(runner, cxx, times=lake.TIMES)
    inputs = {}
    for label, tree, digest in (('baseline', baseline, before), ('candidate', SHADERS, after)):
        require(lake.bind(tree) == digest, 'Shader source changed')
        runner.draws = []
        lake.capture(runner, label, 0, times[0], fields[0], lake.LOW)
        require(len(runner.draws) == 2, 'Expected capture followed by resolve')
        inputs[label] = runner.draws
    stages = {}
    for i, name in enumerate(('gbuffers_water', 'composite1')):
        batches = []
        for j, label in enumerate(('baseline', 'candidate', 'candidate', 'baseline')):
            values = runner.measure(*inputs[label][i], 4*i+j)
            batches.append(dict(version=label, gpu_ns=values, median_us=median(values)/1000))
        summary = {}
        for label in inputs:
            ordered = sorted(v for run in batches if run['version'] == label for v in run['gpu_ns'])
            summary[label] = dict(median_us=median(ordered)/1000, p10_us=ordered[4]/1000,
                                  p90_us=ordered[44]/1000)
        stages[name] = dict(summary=summary, batches=batches)
    require(lake.bind(baseline) == before and lake.bind(SHADERS) == after, 'Shader source changed')
    return dict(ok=True, shader_sha256=after, baseline_sha256=before, gl=runner.gl,
                crop=[lake.W, lake.H], camera_height_m=lake.LOW.eye, time_s=times[0],
                stages=stages, warmups_per_batch=6, queries_per_batch=25,
                scope='GL_TIME_ELAPSED on a shared GPU, independent contexts in baseline, candidate, '
                      'candidate, baseline order per stage. Each build consumes its own capture. '
                      'One low-angle crop, SSR, foam and bloom disabled. No compute, post, transfer '
                      'or host time included. No full-frame or game performance inference.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default=shutil.which('g++') or 'g++')
    args = parser.parse_args()
    output = args.report.resolve()
    require(ROOT.resolve() in output.parents and not output.exists(), 'Choose a fresh project report')
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='fft-timer-') as folder:
        runner = Timer(Path(folder), args.cxx)
        result = elapsed(runner, args.baseline, args.cxx)
        write_text(output, json.dumps(result, indent=2, allow_nan=False)+'\n')
        for entry, data in result['stages'].items():
            print(entry, data['summary'])


if __name__ == '__main__':
    main()
