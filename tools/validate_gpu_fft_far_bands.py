"""Validate a possible FFT long-wave split on the native seven-image graph.

This is a feasibility test. Only the second, temporary GPU run masks H(k,t).
The first run uses untouched production compute programs. Mixing and the
missing-power check use CPU arithmetic on native GPU fields. No material draw,
live Iris test, temporal stability check or performance measurement is made.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

import compile_glsl as glsl
import render_water_fft_gallery as gallery
import validate_gpu as gpu
import validate_water_fft as fft
from validate_water_fft_choppy import retained_energy, spectral_moments


N = fft.N
TIMES = (0., 17., 113.)
PHASES = ((0., 0.), (.19, .76), (.5, .5))
PITCHES = (2., 3., 3.5, 4., 6., 8., 12.)
ANCHOR = 'vec2 slopeX=vec2(-wave.x*height.y,wave.x*height.x);'
MASK = """// Test only. Preserve C0 and mask conjugate pairs of C1 together.
    ivec2 signedMode = min(p, ivec2(64)-p);
    int r2 = signedMode.x*signedMode.x + signedMode.y*signedMode.y;
    if (cascade == 1 && (r2 <= 4 || r2 > 10)) height = vec2(0.0);
    """


def masked_run(context, times, driver):
    scratch = context.scratch
    source = (scratch/'begin.comp').read_text(encoding='utf-8')
    gpu.require(source.count(ANCHOR) == 1, 'Review the H(k,t) injection point')
    masked = source.replace(ANCHOR, MASK + ANCHOR)
    gpu.write_text(scratch/'band.comp', masked)
    images = scratch/'band'
    images.mkdir()
    command = [str(scratch/'gallery-compute.exe'), '--run']
    command.extend(str(scratch/(name+'.comp')) for name in ('setup','band','begin1','begin2'))
    result = subprocess.run(command + [str(images)] + list(map(str,times)),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            encoding='utf-8', timeout=90, env=context.environment)
    gpu.require(result.returncode == 0 and not result.stderr.strip(), result.stdout+result.stderr)
    info = json.loads(result.stdout)
    gpu.require(info['ok'] and info['frames'] == len(times) and info['gl'] == driver['gl'],
                'Unexpected filtered compute device or frame count')
    frames = [{name: gallery.read_field(images/f'{name}-{i}.raw', w, h)
               for name,w,h in (('seed',128,64), ('field',128,64), ('moments',2,66))}
              for i in range(len(times))]
    return frames, hashlib.sha256(masked.encode()).hexdigest()


def slopes(field):
    return [[complex(pixel[1],pixel[2]) for pixel in row[N:]] for row in field]


def power_check(full, low, moment, cut):
    # Same lattice and phase. A second sample of the same modes is coherent.
    maximum = naive_error = 0.
    power = {}
    for fx, fz in PHASES:
        def sample(field, x, y):
            r0, r1 = field[y], field[(y+1)%N]
            j = (x+1)%N
            return ((1-fz)*((1-fx)*r0[x] + fx*r0[j]) + fz*((1-fx)*r1[x] + fx*r1[j]))

        points = [(sample(full,x,y),sample(low,x,y)) for y in range(N) for x in range(N)]
        all_power = retained_energy(moment,fx,fz)
        low_power = retained_energy(cut,fx,fz)
        for p in PITCHES:
            a = 1-fft.smooth(.25,.5,p/fft.MIN_WAVELENGTHS[1])
            b = 1-fft.smooth(.25,.5,p*math.sqrt(10.)/fft.PERIODS[1])
            actual = sum(abs(a*f+(b-a)*s)**2 for f,s in points)/N**2
            prediction = a*a*all_power+(b*b-a*a)*low_power
            naive = a*a*all_power+(b-a)**2*low_power
            gpu.require(-2.e-7 <= prediction <= moment[0]+2.e-7, 'Nonphysical power')
            maximum = max(maximum,abs(actual-prediction))
            naive_error = max(naive_error,abs(actual-naive))
            power[p] = power.get(p,0.)+actual/(moment[0]*len(PHASES))
    gpu.require(maximum < 2.e-7 and naive_error > 1.e-5, 'Coherent variance check failed')
    return dict(max_retained_and_missing_power_error=maximum,
                max_error_if_cross_term_omitted=naive_error,
                retained_fraction_by_footprint=power)


def inspect_frame(seconds, base, masked):
    gpu.require(base['seed'] == masked['seed'], 'Native seed differs between runs')
    gpu.require(all(gallery.finite_image(image) for image in masked.values()),
                'Nonfinite filtered field')
    gpu.require(all(v[3] == 1. for row in masked['field'] for v in row), 'Invalid slope tag')
    c0_delta = max(abs(v-w) for a,b in zip(base['field'],masked['field'])
                   for u,t in zip(a[:N],b[:N]) for v,w in zip(u,t))
    gpu.require(c0_delta < 1.e-6, 'C0 changed during C1 isolation')
    seed = [[complex(*pixel[:2]) for pixel in row[N:]] for row in base['seed']]
    gpu.require(all(abs(a-b) < .0002+.00002*abs(b)
                    for u,v in zip(seed,fft.seeds(1)) for a,b in zip(u,v)), 'Unexpected C1 seed')
    heights, frequency = fft.evolved(seed,1,seconds)

    def select(matrix):
        return [[v if 4 < min(x,N-x)**2+min(y,N-y)**2 <= 10 else 0j
                 for x,v in enumerate(row)] for y,row in enumerate(matrix)]

    raw, band = slopes(base['field']), slopes(masked['field'])
    m0, m1 = base['moments'][64][1], masked['moments'][64][1]
    result = dict(seconds=seconds, max_short_cascade_delta=c0_delta, raw_power=m0[0],
                  band_power=m1[0])
    gpu.require(0 < m1[0] < m0[0], 'Missing or empty isolated band')
    for name,field,moments,coeff,ht in (('full',raw,m0,frequency,heights),
                                        ('band',band,m1,select(frequency),select(heights))):
        oracle = fft.inverse_dft2(coeff)
        error = max(abs(a-b) for u,v in zip(field,oracle) for a,b in zip(u,v))
        moment_error = max(abs(a-b) for a,b in zip(moments,spectral_moments(ht,1)))
        gpu.require(error < 2.e-5 and moment_error < 2.e-7, 'Independent DFT mismatch')
        result[name] = dict(max_slope_vector_error=error,max_moment_error=moment_error)
    result.update(power_check(raw,band,m0,m1))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders', type=Path, default=glsl.SHADERS)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default='g++')
    args = parser.parse_args()
    out = args.report.resolve()
    gpu.require(not out.exists() and out.parent.is_dir(), 'Use a fresh report in an existing directory')
    compiler = shutil.which(args.cxx)
    gpu.require(compiler, 'Missing C++ compiler')
    gallery.SHADERS = glsl.SHADERS = gpu.SHADERS = args.shaders.resolve(strict=True)
    glsl.expand.cache_clear()
    digest = gpu.shader_digest()
    gpu.require((N,fft.PERIODS,fft.MIN_WAVELENGTHS) == (64,(16.,64.),(1.5,8.)), 'Review FFT layout')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='fft-band-') as scratch:
        # native_frames needs only scratch and environment. No extra graphics harness.
        context = SimpleNamespace(scratch=Path(scratch), environment=dict(
            os.environ, TMP=scratch, TEMP=scratch, TMPDIR=scratch))
        full, times, driver = gallery.native_frames(context,compiler,times=TIMES)
        band, patch_hash = masked_run(context,times,driver)
        data = [inspect_frame(t,a,b) for t,a,b in zip(times,full,band)]
        gpu.require(band[0]['field'] != band[1]['field'], 'Isolated field stopped moving')
        gpu.require(digest == gpu.shader_digest(), 'Shader sources changed during capture')
    report = dict(ok=True, shader_digest=digest, temporary_begin_sha256=patch_hash,
                  scope='Native full and masked FFT. CPU slope mixing and variance. No draw, Iris or timing.',
                  device=driver['gl'], mask='cascade 1, 4 < nx^2+nz^2 <= 10, 12 Hermitian pairs',
                  footprints_m_per_pixel=PITCHES, bilinear_phases=PHASES, frames=data)
    with out.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(report,stream,indent=2,allow_nan=False)
        stream.write('\n')
    print('PASS', digest, max(row['max_retained_and_missing_power_error'] for row in data))


if __name__ == '__main__':
    main()
