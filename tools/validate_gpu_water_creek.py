"""Shallow streams. Native waterFlowFrame on a moving patch over a 100 s loop.

Measure direction, amplitude, angular continuity, alias rejection and speed
separately. The optional lantern gallery isolates the current in composite1.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree
import validate_gpu_water_angles as angles
import validate_gpu_water_diagonal as diag
import validate_gpu_water_harmonics as harmonics


# Both sides of the old cancellation and the new 1:6 crossing, including
# the two shoulders of the ramp. Test all sign and axis permutations.
RATIOS = ((12,1),(50,7),(7,1),(6,1),(4,1))
DIRECTIONS = tuple((x,z) for m,n in RATIOS for a,b in ((m,n),(n,m))
                   for x in (a,-a) for z in (b,-b))


def measure(runner, trees):
    data, anchors = {}, {}
    for name,tree in trees.items():
        compass,anchors[name] = angles.sweep(runner,tree)
        streams = harmonics.tracks(runner,tree,DIRECTIONS)
        floor = min(streams,key=lambda k:streams[k]['min_ratio'])
        data[name] = dict(shader_sha256=compass['sha256'],compass=compass,
                          minimum=streams[floor]['min_ratio'],minimum_at=floor,streams=streams)
        print(name,floor,data[name]['minimum'],flush=True)
    old,new = data['baseline'],data['candidate']
    require(old['shader_sha256'] != new['shader_sha256'],'Compare distinct revisions')
    anchor = max(diag.peak(v,anchors['candidate'][k]) for k,v in anchors['baseline'].items())
    steps = harmonics.angular_check(runner,trees['candidate'])
    steps['17.375'] = new['compass']['controls']['angle_step_peak']
    summary = new['compass']['uniform']
    key = str((7,-1))
    checks = dict(reproduced=old['streams'][key]['half_ratio']<.07,
                  restored=new['streams'][key]['half_ratio']>.70,
                  retained=new['minimum']>.40, unchanged_anchors=anchor<1e-6,
                  downhill=summary['wins']==summary['samples']==288,
                  similarity=summary['down']['p10']>.90,
                  strength=summary['rms_ratio']['p10']>.75,
                  quarter_degree=max(steps.values())<.004)
    for rows in new['compass']['exact_ratios'].values():
        require(all(r['down']>.995 and r['lead']>.05 and abs(r['rms_ratio']-1.)<.02 for r in rows),
                'Lost 1:3 direction')
    clock = harmonics.clock_controls(runner,DIRECTIONS)
    print(checks,flush=True)
    return dict(ok=all(checks.values()),scope=__doc__,graphics=runner.gl,checks=checks,
                shader_sha256=new['shader_sha256'],axis_error=anchor,clock=clock,
                angle_peaks=steps,pitch_m=diag.PITCH,side_px=harmonics.TILE,grade=angles.SLOPE,
                speed_m_s=diag.SPEED,times_s=harmonics.TIMES,**data)


def sites(runner, tree):
    """Independent slopes and positions. Focus on the half-clock failure."""
    import math
    digest = bind(tree)
    pair = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=1.,WATER_WAVE_SPEED=1),
                       wrapper=diag.instrument())
    origins = ((11.,62.,-9.),(-14.,28.,127.75),(81.,18.,43.),(127.75,63.,-.15))
    grades = (1./16,1./8,3./16)
    times = (0.,26.,49.5,49.96875,50.,50.03125,50.5,68.)
    # Independent of the pitch and headings used by harmonics.tracks.
    headings = [(x,z) for m,n in ((16,1),(9,1),(13,2),(11,2),(5,1),(7,2))
                for a,b in ((m,n),(n,m)) for x in (a,-a) for z in (b,-b)]
    records = []
    for origin in origins:
        cases = {}
        for dx,dz in headings:
            x,z = dx/math.hypot(dx,dz),dz/math.hypot(dx,dz)
            for grade in grades:
                for t in times:
                    move = tuple(base+v*diag.SPEED*t for base,v in zip(origin,(x,-grade,z)))
                    cases[dx,dz,grade,t] = ((x*grade,1.,z*grade,t),move+(.125,))
        samples = diag.draw(runner,pair,cases,16,36)
        ratios = []
        for (x,z,grade,t),values in samples.items():
            if t==0.:
                continue
            start = angles.power(samples[x,z,grade,0.])
            require(start>1e-5,'Missing slope at reference position')
            ratios.append((math.sqrt(angles.power(values)/start),[x,z,grade,t]))
        ratios.sort()
        records.append(dict(origin=origin,comparisons=len(ratios),minimum=ratios[0][0],
                            minimum_at=ratios[0][1],p10=ratios[len(ratios)//10][0],
                            under_quarter=sum(v<.25 for v,_ in ratios)))
    require(gpu.shader_digest()==digest,'Input changed')
    return dict(shader_sha256=digest,grades=grades,times_s=times,headings=headings,
                tile_px=16,pitch_m=.125,positions=records)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--gallery',action='store_true')
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Use a fresh output directory outside shaders')
    dest.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=dest,prefix='draw-') as temp:
            work = Path(temp)
            revision,base = archived_tree(work,'10bc486a965ea1b30073b0e31d03105e1d6e059a')
            trees = dict(baseline=base/'shaders',candidate=current)
            with sequence(work,args.cxx) as runner:
                result = measure(runner,trees)
                result['reference_commit'] = revision
                result['sites'] = {k:sites(runner,v) for k,v in trees.items()}
                for entry in result['sites']['candidate']['positions']:
                    require(entry['under_quarter']==0,'Weak current at an independent site')
                if args.gallery:
                    import creek_gallery
                    result['gallery'] = creek_gallery.compare(runner,trees,dest)
                for k,v in trees.items():
                    require(bind(v)==result[k]['shader_sha256'],'Shader inputs changed')
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as out:
        json.dump(result,out,indent=2,allow_nan=False)
        out.write('\n')
    require(result['ok'],'Failed near-axis checks')


if __name__=='__main__':
    main()
