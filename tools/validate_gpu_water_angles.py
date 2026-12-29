"""Track native waterFlowFrame over a compass sweep and four clock phases.

Each sample follows an optical ripple for 0.5 seconds over a fixed slope.
The first 72 directions have equal angular weight. Two extra 1:3 and 3:1
probes are reported separately. No lighting, mesh simulation or game timing.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
from statistics import mean, median
import tempfile

import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_diagonal as diag
from render_water_shore_sequence import Sequence
from render_water_shore_breakup import bind


SIZE = 24
SLOPE = math.sqrt(2.)/8
TIMES = (0., .25, 17.375, 99.875)
STEP = 5
COMPASS = tuple(range(0, 360, STEP))
RATIOS = {'1:3': math.degrees(math.atan2(3, 1)), '3:1': math.degrees(math.atan2(1, 3))}
ANGLES = (*COMPASS, *RATIOS.values())
METRICS = ('down', 'up', 'fixed', 'lead', 'rms_ratio', 'rms_initial', 'rms_final')


def tile_cases():
    cases = {}
    for a in ANGLES:
        rad = math.radians(a)
        x,z = (0. if abs(v)<1e-12 else v for v in (math.cos(rad),math.sin(rad)))
        n = (x*SLOPE, 1., z*SLOPE)
        # Unit horizontal travel along steepest descent, constrained to the plane.
        shift = tuple(v * diag.SPEED * diag.DELTA for v in (x, -SLOPE, z))
        for t in TIMES:
            for tag, sign in (('initial',0), ('down',1), ('up',-1), ('fixed',0)):
                clock = t if tag=='initial' else t + diag.DELTA
                cases[a,t,tag] = (n+(clock,), tuple(v*sign for v in shift)+(diag.PITCH,))
    return cases


def power(values):
    return sum(v*v for v in values)


def track(samples,a,t):
    first = samples[a,t,'initial']
    final = samples[a,t,'down']
    normalizer = power(samples[a,0.,'initial'])
    down = diag.compare(first, final)
    up, fixed = (diag.compare(first, samples[a,t,tag])['correlation'] for tag in ('up','fixed'))
    return dict(angle=a, time=t, down=down['correlation'], up=up, fixed=fixed,
                lead=down['correlation']-max(up, fixed), rms_ratio=down['rms_ratio'],
                rms_initial=math.sqrt(power(first)/normalizer),
                rms_final=math.sqrt(power(final)/normalizer))


def distribution(rows, name):
    ordered = sorted(rows, key=lambda r:r[name])
    values = [r[name] for r in ordered]
    return dict(min=values[0], min_at=[ordered[0]['angle'],ordered[0]['time']],
                p10=values[math.floor(.1*(len(values)-1))], median=median(values),
                mean=mean(values), p90=values[math.floor(.9*(len(values)-1))],
                max=values[-1], max_at=[ordered[-1]['angle'],ordered[-1]['time']])


def summarize(rows):
    return dict(samples=len(rows), wins=sum(r['lead']>0 for r in rows),
                **{name:distribution(rows,name) for name in ('down','lead','rms_ratio','rms_final')})


def sweep(runner, tree):
    digest = bind(tree)
    pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1., WATER_WAVE_SPEED=1),
                       wrapper=diag.instrument())
    samples = diag.draw(runner,pair,tile_cases(),SIZE,40)
    rows = [track(samples,a,t) for a in COMPASS for t in TIMES]
    exact = {name:[track(samples,a,t) for t in TIMES] for name,a in RATIOS.items()}
    require(gpu.shader_digest()==digest, 'Shader changed during compass sweep')
    summary = summarize(rows)
    print(digest,'wins',summary['wins'],'of',len(rows),flush=True)
    for name in ('down','lead','rms_ratio','rms_final'):
        print(name, summary[name], flush=True)
    print('Exact',[(key,row['down'],row['rms_final']) for key,value in exact.items()
                   for row in value if row['time']==0],flush=True)
    # The legacy probe also tests the 3600 s wrap, distant filtering,
    # advected waterfall, four true diagonals and 1440 quarter-degree steps.
    controls, anchors = diag.evaluate(runner,tree)
    require(controls['sha256']==digest, 'Control shader mismatch')
    for key, group in controls['diagonals'].items():
        d = group['down']
        require(d['correlation']>.995 and abs(d['rms_ratio']-1.)<.01
                and d['relative_error']<.025 and
                d['correlation']>max(group[k]['correlation'] for k in ('up','fixed'))+.1,
                'Lost diagonal motion '+key)
    print('Peak angular shift',controls['angle_step_peak'], 'at', controls['peak_at_deg'],flush=True)
    # Compact raw observations preserve every probe and the direction controls.
    fields = ('angle', 'time', *METRICS)
    return dict(sha256=digest, uniform=summary, by_time={str(t):summarize(
                    [r for r in rows if r['time']==t]) for t in TIMES},
                exact_ratios=exact, controls=controls, fields=fields,
                observations=[[round(r[k],8) for k in fields] for r in rows]), anchors


def check_sweep(before, after):
    """Check directional tracking and amplitude separately from continuity."""
    old, new = before['uniform'], after['uniform']
    require(old['samples']==new['samples']==len(COMPASS)*len(TIMES), 'Incomplete sweep')
    checks = {
        'compass_motion': new['wins']==new['samples'] and new['wins']>old['wins'],
        'tail_similarity': new['down']['p10']>.90 and new['down']['p10']>old['down']['p10']+.15,
        'tail_strength': new['rms_ratio']['p10']>.75 and
                         new['rms_ratio']['p10']>old['rms_ratio']['p10']+.12,
        'absolute_strength': new['rms_final']['median']>.88 and
                             new['rms_final']['median']>old['rms_final']['median']+.15,
        'quarter_degree': after['controls']['angle_step_peak']<.004,
    }
    for name in RATIOS:
        prior = before['exact_ratios'][name][0]
        current = after['exact_ratios'][name]
        checks['baseline_'+name] = prior['rms_ratio']<.60
        checks['recovered_'+name] = all(row['down']>.995 and row['lead']>.05 and
                                        abs(row['rms_ratio']-1.)<.02 for row in current)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--shaders', type=Path, default=gpu.SHADERS)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--cxx', default=shutil.which('g++'))
    args = parser.parse_args()
    output = args.report.resolve()
    trees = (args.baseline, args.shaders)
    require(args.cxx and not output.exists() and not any(tree.resolve() in output.parents
            for tree in trees), 'Use a new output outside the shader directories')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='compass-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            before,reference = sweep(runner,args.baseline)
            after,current = sweep(runner,args.shaders)
    require(before['sha256']!=after['sha256'], 'Compare two different shader trees')
    errors = {str(k):diag.peak(v,current[k]) for k,v in reference.items()}
    checks = check_sweep(before,after)
    checks['axis_fall_flat'] = max(errors.values())<1e-6
    report = dict(ok=all(checks.values()),checks=checks,shader_sha256=after['sha256'],scope=__doc__,graphics=runner.gl,
                  pitch_m=diag.PITCH, pixels_per_tile=SIZE**2, slope=SLOPE, step_deg=STEP,
                  times_s=TIMES, interval_s=diag.DELTA, horizontal_speed_m_s=diag.SPEED,
                  metric='All three tangent components. Down, up and fixed are cosine similarities '
                         'to each start. Lead compares down to the stronger counterexample. '
                         'RMS ratio uses the local start, initial and final use time zero on that plane. '
                         'Extrema positions give [angle degrees from +X toward +Z, start seconds].',
                  before=before,after=after,baseline_sha256=before['sha256'],control_max_errors=errors)
    gpu.write_text(output,json.dumps(report,allow_nan=False,indent=2)+'\n')
    require(report['ok'], 'Failed current checks '+str([k for k,v in checks.items() if not v]))


if __name__=='__main__':
    main()
