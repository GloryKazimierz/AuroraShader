"""Stress oblique currents at old and new equal-weight headings and around the entire clock.

The native probe uses waterFlowFrame, including tangent projection and filtering.
Positions follow the reference slope downstream. Normal RMS is measured across
a patch, separately from the shape correlation used for directional tracking.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import validate_gpu as gpu
from validate_gpu import require
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu_water_angles as angles
import validate_gpu_water_diagonal as diag


# Solve u=0.5 in each sector. The slope-ratio ramp used 1/2 and 5/6.
# The tangent-of-angle ramp instead crosses at 31/63 and 23/28.
DIRECTIONS = [(x,z) for m,n in ((2,1),(6,5),(63,31),(28,23)) for a,b in ((m,n),(n,m))
              for x in (a,-a) for z in (b,-b)]
# Sample both halves of the 100 s clock. Densify the interval around 50 s.
TIMES = sorted({i*.5 for i in range(201)} | {50.+i/32 for i in range(-32,33)})
TILE = 18


def tracks(runner,tree,directions=DIRECTIONS):
    digest = bind(tree)
    pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1.,WATER_WAVE_SPEED=1),
                       wrapper=diag.instrument())
    records = {}
    for offset in range(0,len(directions),4):
        cases = {}
        for dx,dz in directions[offset:offset+4]:
            horizontal = math.hypot(dx,dz)
            x,z = dx/horizontal,dz/horizontal
            for t in TIMES:
                ds = diag.SPEED*t
                cases[(dx,dz),t] = ((x*angles.SLOPE,1.,z*angles.SLOPE,t),
                                     (ds*x,-ds*angles.SLOPE,ds*z,diag.PITCH))
            for t in (3600.,100.,-1.):
                # Fixed world position to compare phase loops. Negative key
                # is a distant footprint, deliberately above the cutoff.
                cases[(dx,dz),'fixed',t] = ((x*angles.SLOPE,1.,z*angles.SLOPE,max(t,0.)),
                                             (0.,0.,0.,8. if t<0 else diag.PITCH))
        samples = diag.draw(runner,pair,cases,TILE,32)
        for key in directions[offset:offset+4]:
            first = samples[key,0.]
            wrap = max(diag.peak(samples[key,'fixed',t],first) for t in (100.,3600.))
            far = max(map(abs,samples[key,'fixed',-1.]))
            require(wrap==far==0.,'Clock or minification failure '+str(key))
            initial = angles.power(first)
            require(initial>1e-5,'Empty initial field')
            strength = [math.sqrt(angles.power(samples[key,t])/initial) for t in TIMES]
            name = str(key)
            records[name] = dict(min_ratio=min(strength),minimum_s=TIMES[strength.index(min(strength))],
                                 half_ratio=strength[TIMES.index(50.)], max_ratio=max(strength),
                                 start_rms=math.sqrt(initial/(TILE*TILE)), wrap=wrap, far=far,
                                 relative_rms=[round(v,7) for v in strength])
    require(digest==gpu.shader_digest(),'Changed flow tree')
    return records


def angular_check(runner,tree):
    bind(tree)
    pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1.,WATER_WAVE_SPEED=1),
                       wrapper=diag.instrument())
    count = 1440
    peaks = {}
    for t in (0.,.25,49.,49.5,50.,50.5,51.,99.875):
        cases = {}
        for i in range(count):
            theta = i*math.tau/count
            plane = (math.cos(theta)*angles.SLOPE,1.,math.sin(theta)*angles.SLOPE,t)
            cases[i] = (plane,(5.,8.,6.,diag.PITCH))
        data = diag.draw(runner,pair,cases,12,48)
        peaks[str(t)] = max(diag.peak(data[i],data[(i+1)%count]) for i in range(count))
    return peaks


def validate(runner,trees):
    data = {}
    anchors = {}
    for label,tree in trees.items():
        compass,anchors[label] = angles.sweep(runner,tree)
        data[label] = dict(shader_sha256=compass['sha256'],sweep=compass,
                           streams=tracks(runner,tree))
    old,new = data['before'],data['after']
    require(old['shader_sha256']!=new['shader_sha256'],'Use distinct revisions')
    axis = max(diag.peak(v,anchors['after'][k]) for k,v in anchors['before'].items())
    lost = [k for k,v in old['streams'].items() if v['half_ratio']<.001]
    summary = new['sweep']['uniform']
    floors = {label:min(new['streams'][str(key)]['min_ratio'] for key in group)
              for label,group in [('old_headings',DIRECTIONS[:16]),('new_headings',DIRECTIONS[16:])]}
    minimum = min(floors.values())
    steps = angular_check(runner,trees['after'])
    steps['17.375'] = new['sweep']['controls']['angle_step_peak']
    expected = [(-2,-1),(-1,2),(-1,-2),(6,5),(-5,6)]
    checks = dict(reproduced=all(str(k) in lost for k in expected),
                  retained=minimum>.40, unchanged_anchors=axis<1e-6,
                  downhill=summary['wins']==summary['samples']==288,
                  similarity=summary['down']['p10']>.90,
                  strength=summary['rms_ratio']['p10']>.75,
                  quarter_degree=max(steps.values())<.004)
    for rows in new['sweep']['exact_ratios'].values():
        require(all(r['down']>.995 and r['lead']>.05 and abs(r['rms_ratio']-1.)<.02 for r in rows),
                'Lost 1:3 anchor')
    print('Half-cycle losses',lost,'new minimum RMS ratio',minimum,'checks',checks,flush=True)
    return dict(ok=all(checks.values()),scope=__doc__,graphics=runner.gl,checks=checks,
                shader_sha256=new['shader_sha256'],before_cancelled=lost,axis_error=axis,
                angle_peaks=steps,minimum_ratio=minimum,floors=floors,pitch_m=diag.PITCH,side_px=TILE,grade=angles.SLOPE,
                speed_m_s=diag.SPEED,times_s=TIMES,**data)


def clock_controls(runner,directions=DIRECTIONS):
    """Hold the surface patch fixed while changing speed, grade and clock."""
    grades = (1./16,1./8,angles.SLOPE,.5,1.,2.)
    times = (0.,12.5,25.,50.,100.,3600.)
    cases = {}
    for direction in directions:
        x,z = direction
        for grade in grades:
            k = grade/math.hypot(x,z)
            for t in times:
                cases[direction,grade,t] = ((x*k,1.,z*k,t),(5.,8.,6.,diag.PITCH))
    fields = {}
    for speed in (0,1,2):
        pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=.6,WATER_WAVE_SPEED=speed),
                           wrapper=diag.instrument())
        fields[speed] = diag.draw(runner,pair,cases,12,36)
    errors = {'static':0.,'double':0.,'wrap':0.}
    moving = 0
    for key in directions:
        for grade in grades:
            start = fields[1][key,grade,0.]
            moving += diag.peak(start,fields[1][key,grade,12.5])>1e-5
            for t in times:
                errors['static'] = max(errors['static'],diag.peak(fields[0][key,grade,t],start))
                if 2*t in times:
                    errors['double'] = max(errors['double'],diag.peak(fields[2][key,grade,t],
                                                                      fields[1][key,grade,2*t]))
            for speed in (1,2):
                errors['wrap'] = max(errors['wrap'],diag.peak(fields[speed][key,grade,3600.],start))
    require(max(errors.values())<1e-6 and moving==len(directions)*len(grades),
            'Invalid speed or wrap '+str((errors,moving)))
    return dict(grades=grades,times_s=times,speeds=[0,1,2],strength=.6,active_patches=moving,
                max_errors=errors,observations=len(cases)*len(fields))


def interactions(runner):
    from validate_gpu_water_current import current_tests
    from validate_gpu_water_interactions import interaction_tests
    result = dict(water_current=current_tests(runner),water_ripples=interaction_tests(runner),
                  clock=clock_controls(runner))
    result.update(ok=True,shader_sha256=gpu.shader_digest(),graphics=runner.gl,
                  scope='Production flow capture, material, waterfall, wake, rain and flow clock controls. Synthetic OpenGL draws only.',
                  draws=len(list(runner.scratch.glob('render-*.txt'))))
    return result


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--interactions',action='store_true',help='Run adjacent rain, wake and waterfall controls instead')
    p.add_argument('--baseline',type=Path)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    out = args.report.resolve()
    require(args.baseline or args.interactions,'Need --baseline for directional comparison')
    require(not args.interactions or args.shaders==gpu.SHADERS,'Interaction checks use this checkout')
    trees = dict(after=args.shaders) if args.interactions else dict(before=args.baseline,after=args.shaders)
    require(args.cxx and not out.exists() and all(t.resolve() not in out.parents for t in trees.values()),
            'Supply a compiler and a new report outside both shader trees')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='current-harmonics-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            report = interactions(runner) if args.interactions else validate(runner,trees)
    with out.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(report,indent=2,allow_nan=False)+'\n')
    require(report['ok'],'Current validation failed')


if __name__=='__main__':
    main()
