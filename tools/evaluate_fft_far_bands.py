"""CPU study of angular aliasing and slope power in the Aurora FFT lake.

Run next to validate_water_fft.py with Python 3.10+ and --report out.json.
No GPU, game, or third-party package required. All figures are before the
artistic .12 slope clamp and strength scaling. This measures slope power and
error, not final highlights, frame time or a Minecraft runtime pass.

Each pair's time-mean power is exact for one loop of the deterministic seed.
The pixel model is a centered differential on the horizontal lake, rotated
through 16 headings. World phase is uniform. The ideal reference is a hard
per-axis Nyquist limit after pixel-box averaging. The smooth reference also
uses a per-mode .25-.5 taper using the larger projected axis frequency.
These are comparison references. The current shader tapers a whole cascade
from .25 to .5 of its shortest wavelength based on the longer pixel axis.
This study does not simulate GPU precision, TAA, material branches or motion.
"""
import argparse
import cmath
import json
import math
from functools import lru_cache
from pathlib import Path

import validate_water_fft as fft


N = fft.N
EYE = 1.62
FOCAL = 540.0 / math.tan(math.radians(30.0))
HEADINGS = tuple(i * math.pi / 16 for i in range(16))
FOOTPRINTS = (2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 7, 8, 9, 10, 12, 16)


def sinc(cycles):
    return math.sin(math.pi * cycles) / (math.pi * cycles) if cycles else 1.0


def window(cycles):
    return 1.0 - fft.smooth(.25, .5, cycles)


def pairs(cascade):
    # At nonzero angular frequency the pair's cross term integrates to zero.
    # Count one conjugate pair only and multiply by two for both directions.
    seed = fft.seeds(cascade)
    result = []
    for y in range(N // 2):
        for x in range(N):
            i = x if x < N // 2 else x - N
            if y == 0 and i <= 0:
                continue
            kx, kz = fft.wavevector(x, y, cascade)
            power = 2 * (kx*kx + kz*kz) / N**4 * (
                abs(seed[y][x])**2 + abs(seed[-y % N][-x % N])**2
            )
            if power:
                result.append((i, y, i*i + y*y, power))
    return sorted(result, key=lambda m: (m[2], m[0], m[1]))


@lru_cache(None)
def axis(n, k):
    # Exact E|g|^2, E[g*conj(analytic)], E[g*conj(N-grid)].
    # The last integrand is piecewise quadratic. Two-point quadrature per
    # N-grid interval is exact when the K grid is a divisor of N.
    assert N % k == 0 and abs(n) < k/2
    b = 1.0 - (1.0 - math.cos(math.tau * n/k)) / 3
    c = sinc(n/k)**2

    def sample(t, grid):
        offset = t * grid
        j = math.floor(offset)
        phase = cmath.exp(1j * math.tau * n/grid)
        return phase**j * (1 + (offset-j)*(phase-1))

    u = 0j
    for i in range(N):
        for delta in (-1/math.sqrt(12), 1/math.sqrt(12)):
            t = (i + .5 + delta)/N
            u += sample(t, k) * sample(t, N).conjugate() / (2*N)
    assert abs(u.imag) < 1e-12
    return b, c, u.real


@lru_cache(None)
def bilinear(i, j, k):
    return tuple(x*y for x, y in zip(axis(i, k), axis(j, k)))


def projected(modes, period, p, theta):
    # Center row-offset d gives h*f/(d^2 - .25) m/pixel vertically.
    d = math.sqrt(EYE*FOCAL/p + .25)
    width = EYE/d
    co, si = math.cos(theta), math.sin(theta)
    for i, j, r2, energy in modes:
        fx = (i*co-j*si)*width/period
        fy = (i*si+j*co)*p/period
        f = max(abs(fx), abs(fy))
        over = f >= .5 - 1.e-12
        ideal = 0.0 if over else sinc(fx)*sinc(fy)
        smooth = ideal * window(f)
        yield i, j, r2, energy, over, ideal, smooth


def transfer(strategy, p, r2, smooth):
    # c1 only. Full grid plus a same-phase residual, never two full low bands.
    base = window(p / fft.MIN_WAVELENGTHS[1])
    kind, cutoff2, grid = strategy
    if kind == 'stretch':
        return window(p/16.), 0.0, N
    if r2 > cutoff2:
        return base, 0.0, N
    if kind == 'analytic':
        return base, max(0.0, smooth-base), 0
    low = window(p * math.sqrt(cutoff2) / fft.PERIODS[1])
    return base, low - base, grid


def evaluate(modes, p, strategy):
    keys = ('power', 'primary_alias', 'interpolation_images', 'smooth_mse',
            'ideal_mse', 'smooth_improvement', 'ideal_improvement')
    totals = dict.fromkeys(keys, 0.0)
    directional = []
    for theta in HEADINGS:
        values = dict.fromkeys(keys, 0.0)
        for i, j, r2, e, over, ideal, smooth in projected(modes, fft.PERIODS[1], p, theta):
            a, b, k = transfer(strategy, p, r2, smooth)
            b0, c0, _ = bilinear(i, j, N)
            bk, ck, cross = bilinear(i, j, k) if k else (1.0, 1.0, c0)
            power = a*a*b0 + b*b*bk + 2*a*b*cross
            primary = a*c0 + b*ck
            baseline = window(p/fft.MIN_WAVELENGTHS[1])
            values['power'] += e*power
            values['primary_alias'] += e*primary**2*over
            # Reconstruction image energy is an upper bound on additional
            # folded energy. We do not assume every image is out of band.
            values['interpolation_images'] += e*max(0., power-primary**2)
            for label, ref in (('smooth', smooth), ('ideal', ideal)):
                mse = power - 2*primary*ref + ref**2
                assert mse >= -1.e-11
                base_mse = baseline**2*b0 - 2*baseline*c0*ref + ref**2
                values[label+'_mse'] += e*mse
                values[label+'_improvement'] += e*(base_mse-mse)
        directional.append(values['smooth_improvement'])
        for key in keys:
            totals[key] += values[key] / len(HEADINGS)
    totals['worst_heading_smooth_improvement'] = min(directional)
    denominator = sum(m[3] for m in modes)
    return {key: round(value/denominator, 9) for key, value in totals.items()}


def targets(modes, c, p):
    raw = sum(m[3] for m in modes)
    headings = []
    for theta in HEADINGS:
        samples = list(projected(modes, fft.PERIODS[c], p, theta))
        headings.append([sum(m[t]**2*m[3] for m in samples)/raw for t in (-2, -1)])
    return {tag: dict(mean=round(sum(v)/len(v), 9), lo=round(min(v), 9),
                      hi=round(max(v), 9))
            for tag, v in zip(('ideal', 'smooth'), zip(*headings))}


def phase_check(modes, cutoff2=10):
    """Check a sparse C1-only reconstruction and the coherent power split.

    A 64x64 auxiliary grid at the same world anchor uses 12 unique heights,
    indexed by signed frequency. A 64-entry complex table suffices at texel
    centers. This validates the math in double precision, not GLSL or its cost.
    """
    seed = fft.seeds(1)
    selected = [(i,j) for i,j,r2,_ in modes if 4 < r2 <= cutoff2]
    assert len(selected) == 12
    twists = [cmath.exp(1j*math.tau*n/N) for n in range(N)]
    grid_error = moment_error = energy_error = 0.
    for seconds in (0., 17., 113., fft.LOOP_SECONDS):
        heights, slopes = fft.evolved(seed, 1, seconds)
        low = [[s if 4 < min(x, N-x)**2 + min(y, N-y)**2 <= cutoff2 else 0j
                for x, s in enumerate(row)] for y, row in enumerate(slopes)]
        reference = fft.ifft2(low)
        full_field = fft.ifft2(slopes)
        sparse = []
        for i, j in selected:
            kx, kz = fft.wavevector(i % N, j, 1)
            sparse.append((i, j, heights[j][i % N], -2*complex(kx,kz)/N**2))
        for y in range(N):
            for x in range(N):
                result = sum(factor*(h*twists[(x*i+y*j) % N]).imag
                             for i,j,h,factor in sparse)
                grid_error = max(grid_error, abs(result-reference[y][x]))

        def moments(only_low):
            sums = [0.]*4
            for i,j,r2,_ in modes:
                if only_low and not (4 < r2 <= cutoff2):
                    continue
                k = fft.wavevector(i % N, j, 1)
                power = 2 * math.hypot(*k)**2 * abs(heights[j][i % N])**2 / N**4
                ax, az = 1-twists[i % N].real, 1-twists[j].real
                for idx, factor in enumerate((1.,ax,az,ax*az)):
                    sums[idx] += power*factor
            return sums

        all_moments, low_moments = moments(False), moments(True)
        for fx, fz in ((0.,0.), (.19,.76), (.5,.5)):
            tx, tz = 2*fx*(1-fx), 2*fz*(1-fz)

            def retained(m):
                return m[0]-tx*m[1]-tz*m[2]+tx*tz*m[3]

            def sampled(field, x, y):
                row, nxt = field[y], field[(y+1)%N]
                x1 = (x+1)%N
                return ((row[x]*(1-fx)+row[x1]*fx)*(1-fz) +
                        (nxt[x]*(1-fx)+nxt[x1]*fx)*fz)

            samples = [(sampled(full_field,x,y), sampled(reference,x,y))
                       for y in range(N) for x in range(N)]
            low_actual = sum(abs(lo)**2 for _,lo in samples)/N**2
            moment_error = max(moment_error, abs(low_actual-retained(low_moments)))
            for p in (2., 3., 3.5, 4., 6., 8., 12.):
                a = window(p/fft.MIN_WAVELENGTHS[1])
                b = window(p*math.sqrt(cutoff2)/fft.PERIODS[1])
                # The low band already occurs inside the full field.
                actual = sum(abs(a*full+(b-a)*lo)**2 for full,lo in samples)/N**2
                prediction = a*a*retained(all_moments)+(b*b-a*a)*retained(low_moments)
                assert -1.e-12 <= prediction <= all_moments[0]+1.e-12
                energy_error = max(energy_error, abs(actual-prediction))
    assert max(grid_error, moment_error, energy_error) < 1.e-12
    return {'seconds': [0, 17, 113, fft.LOOP_SECONDS], 'signed_modes': selected,
            'max_complex_slope_error': grid_error, 'max_low_moment_error': moment_error,
            'max_coherent_retained_power_error': energy_error}


def parameters():
    assert fft.MAX_WAVELENGTHS == (8., 32.) and fft.HEIGHT_RMS == (.035,.12)
    assert fft.GRAVITY == 9.81 and fft.LOOP_SECONDS == 600.
    assert all(abs(v-t) < 1.e-9 for v,t in zip(fft.SEED_SCALES, (25.6407373998, 6.3160664518)))
    return {'oracle': 'tools/validate_water_fft.py (gaussian, wavevector, shape, seeds, evolved, ifft2)',
            'shader_sources': ['lib/water_fft_compute.glsl', 'setup.csh', 'begin.csh',
                               'lib/water_fft_sample.glsl', 'lib/water_fft_dynamics.glsl'],
            'grid': N, 'periods_m': fft.PERIODS, 'minimum_wavelengths_m': fft.MIN_WAVELENGTHS,
            'maximum_wavelengths_m': fft.MAX_WAVELENGTHS, 'height_rms_m': fft.HEIGHT_RMS,
            'gravity': fft.GRAVITY, 'loop_s': fft.LOOP_SECONDS, 'seed_scales': fft.SEED_SCALES,
            'direction': [.8,.6], 'wind_length_m': 64/fft.GRAVITY, 'damping_m': .12,
            'spectrum_low_taper': [1.,1.2], 'spectrum_high_taper': [.8,1.],
            'opposing_power_scale': .25, 'gaussian_seed_offset': '0xa511e9b3'}


def study():
    assert (N, fft.PERIODS, fft.MIN_WAVELENGTHS) == (64, (16., 64.), (1.5, 8.))
    short, long = pairs(0), pairs(1)
    cutoffs = (9, 10, 13, 16, 17, 20, 25, 32, 36)
    strategies = {'current': ('full', 0, N), 'unsafe_stretch': ('stretch', 0, N)}
    strategies.update({f'split_r2_{q}': ('split', q, N) for q in cutoffs})
    strategies.update({f'split_r2_{q}_grid_{k}': ('split', q, k)
                       for k in (16, 32) for q in (10, 16, 20)})
    strategies.update({f'analytic_r2_{q}': ('analytic', q, 0) for q in (10, 16, 20)})
    long_power = sum(m[3] for m in long)
    result = {
        'method': 'CPU, exact 600 s seed loop mean, uniform world phase, 16 headings',
        'units': 'power and mean squared slope error divided by raw cascade power',
        'reference': 'box sinc times per-axis Nyquist gate, smooth adds max-axis .25-.5 taper',
        'scene': {'eye_m': EYE, 'fov_deg': 60, 'height_px': 1080},
        'pair_counts': [len(short), len(long)],
        'raw_slope_power': [sum(m[3] for m in short), long_power],
        'long_cuts': {},
        'spectrum': parameters(),
        'scope': 'CPU slopes before clipping and scaling. GPU precision, glints, motion, TAA and game not tested.',
        'comparison': 'Per-mode references do not describe current whole-cascade filtering.',
        'sparse_phase_and_power': phase_check(long),
        'rows': [],
    }
    for q in cutoffs:
        modes = [m for m in long if m[2] <= q]
        result['long_cuts'][q] = {'pairs': len(modes),
            'raw_share': sum(m[3] for m in modes)/long_power,
            'fade_start': 16/math.sqrt(q), 'zero_at': 32/math.sqrt(q)}
    for p in FOOTPRINTS:
        row = {'p_m_per_px': p, 'depth_m': EYE*FOCAL/math.sqrt(EYE*FOCAL/p+.25),
               'short_reference': targets(short, 0, p), 'long_reference': targets(long, 1, p),
               'long': {k: evaluate(long, p, v) for k,v in strategies.items()}}
        for name, stats in row['long'].items():
            if name != 'unsafe_stretch':
                assert stats['primary_alias'] == 0.
        result['rows'].append(row)
    # Equal projected-row weighting, approximated by trapezoids in pixel offset.
    summary = {}
    for name in strategies:
        for start, end, label in ((2, 8, 'transition'), (4, 10, 'far')):
            rows = [r for r in result['rows'] if start <= r['p_m_per_px'] <= end]
            def integral(key, entry):
                return sum((a['depth_m']**-1-b['depth_m']**-1) *
                           (a['long'][entry][key]+b['long'][entry][key])*.5
                           for a,b in zip(rows, rows[1:]))
            for target in ('smooth', 'ideal'):
                summary.setdefault(name, {})[label+'_'+target+'_error_reduction'] = round(
                    integral(target+'_improvement',name) / integral(target+'_mse','current'), 7)
    result['row_weighted_reduction'] = summary
    return result


def summary(data):
    # Keep enough columns to compare against the baseline at each distance.
    entries = ('current', 'unsafe_stretch', 'split_r2_10', 'split_r2_16', 'split_r2_20')
    data['row_columns'] = ['m_per_px', 'long_ideal', 'long_smooth', 'short_smooth',
                           'existing_long', 'unsafe_primary_alias', 'r2_10_power',
                           'r2_16_power', 'r2_20_power', 'r2_10_interpolation_images']
    data['rows'] = [[r['p_m_per_px'], r['long_reference']['ideal']['mean'],
                     r['long_reference']['smooth']['mean'], r['short_reference']['smooth']['mean'],
                     r['long'][entries[0]]['power'], r['long'][entries[1]]['primary_alias'],
                     *[r['long'][k]['power'] for k in entries[2:]],
                     r['long']['split_r2_10']['interpolation_images']] for r in data['rows']]
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', required=True, type=Path, help='Write a new JSON file')
    parser.add_argument('--full', action='store_true', help='Include every strategy at every footprint')
    args = parser.parse_args()
    if args.report.exists():
        parser.error('report already exists, choose a fresh destination')
    data = study()
    with args.report.open('x', encoding='utf-8', newline='\n') as output:
        json.dump(data if args.full else summary(data), output, indent=2, allow_nan=False)
        output.write('\n')
    print('PASS', data['pair_counts'], data['sparse_phase_and_power'])


if __name__ == '__main__':
    main()
