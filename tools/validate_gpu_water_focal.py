"""Paired near-surface TIR, physical-height strip, tiled prepass and remote blockers.

Synthetic 64-pixel strip at 90 degrees vertical FOV. Test the production resolve,
not Minecraft performance. Keep the analytical baseline separate from the new
visibility predictions. Coordinates are bottom up. No temporal history.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_lake_horizon import tile_floor
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_horizon_shadow import _pool, make_scene
from validate_gpu_water_lake_extent import FLAT
from validate_gpu_water_reach import sample
from validate_gpu_water_transport import FORMATS
from water_horizon_reach import reach, HEIGHTS, IMMERSION, WIDTH


def tiles(runner,data,settings):
    textures = [(n,data['textures'][n],FORMATS[n]) for n in ('depthtex1','colortex6','colortex5')]
    uniform = [u for u in data['uniforms'] if u[0]=='gbufferProjectionInverse']
    coarse = runner.render('Bounds',runner.pair('deferred1',settings),WIDTH//8,
                           (data['height']+7)//8,textures,uniform,storage='R32F')
    require(any(p[0]>0. for row in coarse for p in row),'No valid bounds')
    return [('colortex10',coarse,'R32F')]


def guards(runner,data,lights,case):
    x,y = case['x'],case['y']
    fields = data['textures']
    native = fields['colortex0'][y][x]
    tests = [(155,dict(colortex5=(0.,)*4,colortex6=(1.,0.,0.,1.),depthtex1=(.5,0.,0.,1.))),
             (360,dict(colortex8=(1.,0.,0.,0.))), (360,dict(depthtex0=(.5,0.,0.,1.)))]
    require(case['hit_screen'][1]<155<case['first_screen'][1]-128 and
            case['cap_screen'][1]<360<y-128,'Blockers need to be outside original reach')
    results = []
    settings = dict(FLAT,WATER_REFLECTION_STEPS=128,WATER_TRACE_TILES=1)
    for row,changes in tests:
        saved = {n:fields[n][row][x] for n in changes}
        try:
            for name,value in changes.items():
                fields[name][row][x] = value
            raw = sample(runner,data,lights+tiles(runner,data,settings),settings)
            require(raw[y][x]==native,'Crossed remote blocker '+str(changes))
            results.append(dict(pixel=[x,row],changes=changes,output=raw[y][x]))
        finally:
            for name,value in saved.items():
                fields[name][row][x] = value
    return results


def frame(runner,matrices,h,*,depth=IMMERSION,lamps=False):
    scene = _pool(-20.,depth,WIDTH,h)
    scene['uniforms'].extend(matrices)
    if lamps:
        tile_floor(scene,20.)
    return capture(runner,scene,FLAT)


def compare(runner,roots,data,lights,opts,timed=False):
    frames,draws = [],{}
    for key,path in roots.items():
        bind(path)
        img = sample(runner,data,lights,opts)
        draws[key] = (*runner.draws[-1],runner.sources)
        frames.append(img)
    stats = measure(runner,draws,'reach') if timed else {}
    return frames,stats


def sweep(runner,old,tree):
    roots = dict(baseline=old,candidate=tree)
    hashes = {k:bind(path) for k,path in roots.items()}
    require(len(set(hashes.values()))==2,'Distinct revisions required')
    runner.draws = []
    src,lights = make_scene(runner)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    cases = []
    for h in HEIGHTS:
        case = reach(h)
        data = frame(runner,matrices,h)
        x,y = case['x'],case['y']
        native = data['textures']['colortex0'][y][x]
        case['fallback'] = native
        for limit in (64,128):
            opts = dict(FLAT,WATER_REFLECTION_STEPS=limit)
            (a,b),_ = compare(runner,roots,data,lights,opts)
            original = case['trace_weight_'+str(limit)]>0. and case['footprint_cells']<=128
            require((a[y][x]!=native)==original,'Unexpected baseline visibility')
            require(b[y][x]!=native and b[y][x][3]==native[3],'Expected a visible reflection')
            if h<=256:
                require(a==b,'Changed low-resolution strip')
            changed = 0
            for j,row in enumerate(b):
                for i,color in enumerate(row):
                    prior = a[j][i]
                    if prior==color:
                        continue
                    require(all(map(math.isfinite,color)) and color[3]==prior[3] and
                            round(255*data['textures']['colortex8'][j][i][3])==1,
                            'Nonfinite or changed non-exit')
                    changed += 1
            case[str(limit)] = dict(previous=a[y][x],current=b[y][x],changed=changed)
            print(h,limit,changed,b[y][x],flush=True)
        require(case['64']['current']==case['128']['current'],'Expected full confidence on centre ray')
        cases.append(case)

    # h=1080, 128-step baseline. Prove the real 8x8 prepass remains safe.
    tiled = dict(opts,WATER_TRACE_TILES=1)
    grid = tiles(runner,data,tiled)
    (p,q),stats = compare(runner,roots,data,lights+grid,tiled,True)
    require(p==a and q==b,'Tiled and untiled disagree')
    print('Timing',stats['summary'],flush=True)
    blocked = guards(runner,data,lights,case)
    for key,settings in [('guard_disabled',dict(opts,WATER_LAKE_GUARD=0)),
                         ('shadows_disabled',dict(opts,SHADOWS_ENABLED=False))]:
        (p,q),_ = compare(runner,roots,data,lights,settings)
        require(p==q and q[y][x]==native,key+' altered')
    src,lights = make_scene(runner,depth=.15)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    data = frame(runner,matrices,1080,depth=.15)
    (p,q),_ = compare(runner,roots,data,lights,opts)
    require(p==q,'Changed deep immersion')
    require(hashes=={k:bind(v) for k,v in roots.items()},'Shader change')
    return dict(ok=True,scope=__doc__,baseline_sha256=hashes['baseline'],shader_sha256=hashes['candidate'],
                graphics=runner.gl,base=FLAT,cases=cases,tiled_identical=True,blocked=blocked,
                guard_disabled_identical=True,shadows_disabled_identical=True,depth_15cm_identical=True,
                timed_height=1080,timed_base_steps=128,timed_tiles=True,queries_per_version=64,timing=stats)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    old = args.baseline.resolve(strict=True)
    require(not args.report.exists() and all(t not in args.report.resolve().parents for t in (old,gpu.SHADERS)),
            'Choose a fresh report outside both shader trees')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-reach-') as tmp:
        result = sweep(timer(Path(tmp),args.cxx),old,gpu.SHADERS)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
