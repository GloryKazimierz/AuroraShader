"""Compare the material-space current before and after steep-slope advection.

Run production waterFlowFrame on fixed world tangents. Track a patch for
one quarter second downhill, uphill and at rest. The optical
speed is an artistic model, not a measurement of Minecraft fluid simulation.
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
import validate_gpu_water_diagonal as diag


# First three sets match the candidate selection sweep. Last set adds
# intermediate grades around the axial cancellation and sheet handoff.
GROUPS = ((.25,.28,.30,.3125),(.325,.35,.375,.42),(.50,1.,2.,3.),(.75,.875,1.125,1.5))
TIMES = (0.,1.25,17.375,49.5,50.,99.875,2.375,18.625)
BEARINGS = tuple(range(0,360,15))
PITCH = .09


def patch(grade,angle,t,distance=0.,pitch=PITCH):
    radians = math.radians(angle)
    x,z = (0. if abs(v)<1e-12 else v for v in (math.cos(radians),math.sin(radians)))
    ds = distance/math.hypot(grade,1.)
    return (x*grade,1.,z*grade,t),(ds*x,-ds*grade,ds*z,pitch)


def expected(grade):
    descent = grade/math.hypot(grade,1.)
    return 2.56*math.sqrt(descent/(.6+.4*descent))


def length(values):
    return math.sqrt(sum(v*v for v in values))


def similarity(a,b):
    # Near-zero signals have no reliable direction. Count them separately.
    scale = length(a)*length(b)
    return sum(x*y for x,y in zip(a,b))/max(1e-18,scale)


def motion(runner,pair,grades):
    cases = {}
    for g in grades:
        for a in BEARINGS:
            for t in TIMES:
                for label,dt,sign in [('start',0.,0.),('down',.25,1.),('still',.25,0.),('up',.25,-1.)]:
                    cases[g,a,t,label] = patch(g,a,t+dt,sign*dt*expected(g))
    frames = diag.draw(runner,pair,cases,18,60)
    results = {}
    for g in grades:
        powers,cosines,failures = [],[],[]
        for a in BEARINGS:
            reference = length(frames[g,a,0.,'start'])
            require(reference>.001,'Empty start')
            for t in TIMES:
                first = frames[g,a,t,'start']
                ratio = length(first)/reference
                powers.append(ratio)
                down,still,up = (similarity(first,frames[g,a,t,k]) for k in ('down','still','up'))
                cosines.append(down)
                if ratio<=.001 or down<=max(still,up):
                    failures.append([a,t,round(ratio,6),round(down,5),round(still,5),round(up,5)])
        results[str(g)] = dict(tracks=len(powers),wins=len(powers)-len(failures),minimum_ratio=min(powers),
                               mean_similarity=sum(cosines)/len(cosines),minimum_similarity=min(cosines),
                               target_mps=expected(g),failures=failures)
    return results


def velocity_scan(runner,pair):
    # Find the best match without supplying a target speed to the search.
    # Average over four bearings and clock phases to reject periodic aliases.
    cases = {}
    grades = (.5,1.,2.)
    speeds = [i/20 for i in range(0,61)]
    for g in grades:
        for a in (0,90,180,270):
            for t in (0.,1.25,17.375,50.):
                cases[g,a,t,'start'] = patch(g,a,t)
                for speed in speeds:
                    cases[g,a,t,speed] = patch(g,a,t+.25,.25*speed)
    data = diag.draw(runner,pair,cases,16,56)
    scans = {}
    for g in grades:
        active = [(a,t) for grade,a,t,k in cases if grade==g and k=='start'
                  and length(data[g,a,t,k])>.001]
        require(active,'No signal for speed scan')
        curve = [sum(similarity(data[g,a,t,'start'],data[g,a,t,v]) for a,t in active)/len(active)
                 for v in speeds]
        scans[str(g)] = dict(valid=len(active),target_mps=expected(g),best_mps=speeds[curve.index(max(curve))],
                             peak=max(curve),correlations=[round(x,7) for x in curve])
    return scans


def controls(runner,pair):
    cases = {}
    for g in (.125,math.sqrt(2.)/8,.25,.5,.875,1.,1.125,2.,3.,12.):
        for a in (0,45,90,135,180,225,270,315):
            for t in (0.,50.,100.,3600.):
                cases[g,a,t] = patch(g,a,t)
            cases[g,a,'far'] = patch(g,a,50.,pitch=8.)
    for t in (0.,.5,17.375,50.):
        cases['falls',t] = ((0.,0.,1.,t),(0.,0.,0.,PITCH))
    cases['flat'] = ((0.,1.,0.,17.),(0.,0.,0.,PITCH))
    field = diag.draw(runner,pair,cases,24,20)
    roots = [(g,a) for g,a,t in (k for k in field if len(k)==3) if t==0.]
    far = max(max(map(abs,field[g,a,'far'])) for g,a in roots)
    wrap = max(diag.peak(field[g,a,t],field[g,a,0.]) for g,a in roots for t in (100.,3600.))
    require(not any(field['flat']) and far==wrap==0.,'Flat, footprint or time loop changed')
    ratios = {str((g,a)):length(field[g,a,50.])/length(field[g,a,0.]) for g,a in roots}
    return dict(wrap=wrap,far=far,half_cycle=ratios),{k:v for k,v in field.items()
        if k=='flat' or k[0]=='falls' or k[0]<=.18 or k[0]>=12.}


def continuity(runner,pair):
    # Bracket all four handoffs and both staggered time-window resets.
    cases = {}
    for s in (.20,.34,.91,.995):
        for a in (0,37,90,173,238,315):
            for t in (0.,1.25,2.5,17.375,50.,99.875):
                for sign in (-1,1):
                    p = s+sign*1e-6
                    cases[s,a,t,sign] = patch(p/math.sqrt(1.-p*p),a,t)
    for g in (.5,1.,2.):
        for a in (0,45,90,180,270):
            for t in (0.,2.5,5.,47.5,50.,100.):
                for sign in (-1,1):
                    cases['time',g,a,t,sign] = patch(g,a,(t+sign*.0001)%100.)
    frames = diag.draw(runner,pair,cases,18,24)
    errors = {'slope':[],'time':[]}
    for key,values in frames.items():
        if key[-1]==1:
            which = 'time' if key[0]=='time' else 'slope'
            errors[which].append(diag.peak(values,frames[(*key[:-1],-1)]))
    return {k:dict(pairs=len(v),peak=max(v)) for k,v in errors.items()}


def evaluate(runner,trees):
    readings,anchors = {},{}
    for label,root in trees.items():
        digest = bind(root)
        pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1.,WATER_WAVE_SPEED=1),
                           wrapper=diag.instrument())
        checks,anchors[label] = controls(runner,pair)
        grades = {}
        for group in GROUPS:
            grades.update(motion(runner,pair,group))
        readings[label] = dict(shader_sha256=digest,controls=checks,grades=grades,
                               scans=velocity_scan(runner,pair),seams=continuity(runner,pair))
        require(digest==gpu.shader_digest(),'Shader changed')
        print(label,[(k,v['wins'],round(v['minimum_ratio'],3)) for k,v in grades.items()],flush=True)
    old,new = readings.values()
    same = max(diag.peak(v,anchors['after'][k]) for k,v in anchors['before'].items())
    print('Speeds',[(k,v['best_mps'],v['peak']) for k,v in new['scans'].items()],
          'Seams',new['seams'],'anchor error',same,flush=True)
    checks = dict(baseline=old['grades']['1.0']['minimum_ratio']<.001,
                  anchors=same<1e-6,coverage=len(new['grades'])==16,
                  tracks=all(row['wins']==row['tracks']==192 for row in new['grades'].values()),
                  amplitude=min(row['minimum_ratio'] for row in new['grades'].values())>.40,
                  speed=all(abs(row['best_mps']-row['target_mps'])<.10 and row['valid']==16
                            and row['peak']>.95 for row in new['scans'].values()),
                  continuity=max(row['peak'] for row in new['seams'].values())<.001)
    return dict(ok=all(checks.values()),checks=checks,graphics=runner.gl,scope=__doc__,
                shader_sha256=new['shader_sha256'],times=TIMES,bearings=BEARINGS,pitch=PITCH,
                anchor_error=same,speed_step_mps=.05,interval_s=.25,
                failure_columns=['bearing','seconds','relative_rms','down','still','up'],**readings)


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    out = args.report.resolve()
    trees = dict(before=args.baseline,after=args.shaders)
    require(args.cxx and not out.exists() and all(t.resolve() not in out.parents for t in trees.values()),
            'Supply a compiler and a fresh report outside both shader trees')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='rapids-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            report = evaluate(runner,trees)
    with out.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(report,indent=2,allow_nan=False)+'\n')
    require(report['ok'],'Rapids check failed, inspect the report')


if __name__=='__main__':
    main()
