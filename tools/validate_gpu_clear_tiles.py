"""Equivalence and GPU cost of reusing the empty portion of a reflected ray.

Render the 64-column synthetic pool at the stated heights. Real deferred1
bounds, water fragment capture, shadow geometry and composite1. No game or
frame-rate measurement. Coordinates start at the lower left.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_focal import frame, guards, tiles
from validate_gpu_water_horizon_shadow import make_scene
from validate_gpu_water_lake_extent import FLAT
from validate_gpu_water_transport import FORMATS
from water_horizon_reach import reach, WIDTH


def draw(runner,data,lights,settings,storage):
    textures = [(k,v,FORMATS[k]) for k,v in data['textures'].items()] + lights
    uniforms = data['uniforms']
    return runner.render('Prefix',runner.pair('composite1',settings),WIDTH,data['height'],
                         textures,uniforms,optional=[n for n,_,_ in uniforms+textures],storage=storage)


def pair(runner,roots,data,lights,opts,storage,label,timed):
    frames,draws = [],{}
    for k,path in roots.items():
        bind(path)
        frames.append(draw(runner,data,lights,opts,storage))
        draws[k] = (*runner.draws[-1],runner.sources)
    a,b = frames
    require(a==b,label+' changed a pixel')
    output = draws['candidate'][1].read_bytes()
    require(output==draws['baseline'][1].read_bytes(),label+' binary mismatch')
    case = dict(height=data['height'],steps=opts['WATER_REFLECTION_STEPS'],storage=storage,
                matched_pixels=data['height']*WIDTH,raw_sha256=sha256(output).hexdigest())
    if timed:
        case.update(measure(runner,draws,label))
    print(label,case.get('summary',case['matched_pixels']),flush=True)
    return case,b


def run(runner,old,tree):
    roots = dict(baseline=old,candidate=tree)
    hashes = {k:bind(v) for k,v in roots.items()}
    require(len(set(hashes.values()))==2,'Distinct revisions required')
    runner.draws = []
    src,lights = make_scene(runner)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    cases = []
    for h in (256,720,1080):
        data = frame(runner,matrices,h)
        probe = reach(h)
        x,y = probe['x'],probe['y']
        opts = dict(FLAT,WATER_TRACE_TILES=1)
        grid = tiles(runner,data,opts)
        for steps in (64,128):
            opts['WATER_REFLECTION_STEPS'] = steps
            case,image = pair(runner,roots,data,lights+grid,opts,'RGBA32F',
                              'strip'+str(h)+'x'+str(steps),False)
            require(image[y][x]!=data['textures']['colortex0'][y][x],'No active reflection')
            cases.append(case)
            if h==1080:
                other = draw(runner,data,lights,dict(opts,WATER_TRACE_TILES=0),'RGBA32F')
                require(other==image,'Untiled image differs')
                case['untiled_identical'] = True
                measured,_ = pair(runner,roots,data,lights+grid,opts,'RGBA16F','cost'+str(steps),True)
                cases.append(measured)
    blocked = guards(runner,data,lights,probe)
    # A negative bound removes permission to skip. The same expensive
    # shader must then find exactly the same colors by the full walk.
    disabled = [('colortex10',[[(-1.,0.,0.,1.)]*(WIDTH//8) for row in grid[0][1]],'R32F')]
    require(draw(runner,data,lights+disabled,opts,'RGBA32F')==image,'Unknown bounds changed colors')
    require(hashes=={k:bind(v) for k,v in roots.items()},'Shader change')
    return dict(ok=True,scope=__doc__,shader_sha256=hashes['candidate'],baseline_sha256=hashes['baseline'],
                graphics=runner.gl,base=FLAT,width=WIDTH,cases=cases,remote_blockers=blocked,
                invalid_bounds_identical=True,queries_per_timed_case_per_version=64)


def isolated(runner,old,tree):
    """Repeat only the two HDR timing comparisons, with fresh GPU captures."""
    roots = dict(baseline=old,candidate=tree)
    hashes = {k:bind(v) for k,v in roots.items()}
    require(len(set(hashes.values()))==2,'Distinct revisions required')
    runner.draws = []
    src,lights = make_scene(runner)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    data = frame(runner,matrices,1080)
    opts = dict(FLAT,WATER_TRACE_TILES=1)
    grid = tiles(runner,data,opts)
    cases = []
    for steps in (64,128):
        opts['WATER_REFLECTION_STEPS'] = steps
        measured,_ = pair(runner,roots,data,lights+grid,opts,'RGBA16F','cost'+str(steps),True)
        cases.append(measured)
    require(hashes=={k:bind(v) for k,v in roots.items()},'Shader change')
    return dict(ok=True,scope=__doc__,shader_sha256=hashes['candidate'],baseline_sha256=hashes['baseline'],
                graphics=runner.gl,base=FLAT,width=WIDTH,cases=cases,queries_per_timed_case_per_version=64)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    p.add_argument('--cost-only',action='store_true',help='Repeat both 1080 HDR timings without the larger matrix')
    args = p.parse_args()
    old = args.baseline.resolve(strict=True)
    require(not args.report.exists() and all(t not in args.report.resolve().parents for t in (old,gpu.SHADERS)),
            'Choose a new report outside both shader trees')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-clear-') as tmp:
        result = (isolated if args.cost_only else run)(timer(Path(tmp),args.cxx),old,gpu.SHADERS)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
