"""Finite pool edge and multi-pixel wave reflection regression.

The comparison uses a 192 x 128 pitch-only pool and 64 screen steps. The
light and water fragment captures are shared across both shader trees.
Timing excludes capture, transfers, readback and the rest of a game frame.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_lake_extent import WAVE, counts, view
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_shadow import make_scene
from validate_gpu_water_lake_horizon import draw
from water_extent_reference import classify


FLAT = dict(WAVE,WATER_WAVES=0)
PITCHES = (19.5,19.75,20.,20.+1./6.,20.25,20.5)


def pair(runner,roots,hashes,data,light,options,timing=None):
    runner.draws = []
    draws,frames = {},[]
    for key,path in roots.items():
        require(bind(path)==hashes[key],'Shader changed during comparison')
        frame = draw(runner,data,light,options)
        frames.append(frame)
        draws[key] = (*runner.draws[-1],runner.sources)
    changes = counts(data,*frames)
    if timing:
        changes.update(measure(runner,draws,timing))
    return frames,changes


def midline(data,frames):
    # Compare each side to an independent room intersection and W1 trace.
    # Disagreement near a silhouette is counted explicitly, never "correct".
    native = data['textures']['colortex0']
    checks = dict(inside=0,outside=0,ambiguous=0,previous_errors=0,current_errors=0)
    for y in range(47,63):
        for x in (95,96):
            ref = classify(data,x,y)
            if not ref['reliable']:
                checks['ambiguous'] += 1
                continue
            wet = ref['w1_inside']
            checks['inside' if wet else 'outside'] += 1
            for name,frame in zip(('previous_errors','current_errors'),frames):
                checks[name] += (frame[y][x]!=native[y][x])!=wet
    return checks


def moved_bank(runner,data,expected):
    # Move the far edge only in the independent light fixture. We query
    # probes on which the last camera sample falls inside all three pools.
    native = data['textures']['colortex0']
    require(expected[53][96]==native[53][96] and expected[60][96]!=native[60][96],'Inactive edge controls')
    result = []
    for z,y,wet in ((-14,53,True),(-4,60,False)):
        _,light = make_scene(runner,bounds=(-6,6,z,5))
        frame = draw(runner,data,light,FLAT)
        require((frame[y][96]!=native[y][96])==wet,'Reflection ignored moved shoreline')
        result.append(dict(far_z=z,probe=[96,y],reflected=wet))
    return result


def blocked(runner,data,light,options,x,y,pixels):
    fields = data['textures']
    native = fields['colortex0'][y][x]
    result = []
    for i,j in pixels:
        for name,value in (('colortex8',(1.,0.,0.,0.)),('colortex9',(-1.,0.,0.,1.)),
                           ('depthtex0',(.5,0.,0.,1.))):
            row = fields[name][j]
            saved,row[i] = row[i],value
            frame = draw(runner,data,light,options)
            row[i] = saved
            require(frame[y][x]==native,f'Crossed {name} in {(i,j)}')
            result.append(dict(pixel=[i,j],layer=name))
    return result


def run(runner,old,tree):
    roots = dict(baseline=old,candidate=tree)
    hashes = {k:bind(p) for k,p in roots.items()}
    require(hashes['baseline']!=hashes['candidate'],'Two revisions required')
    runner.draws = []
    src,light = make_scene(runner)
    static = []
    for angle in PITCHES:
        data = view(runner,src,angle,None)
        timed = {19.5:'extent',20.:'crossing'}.get(angle)
        frames,case = pair(runner,roots,hashes,data,light,FLAT,timed)
        case.update(elevation=angle,reference=midline(data,frames))
        print(angle,case['added'],case['removed'],case['reference'],case.get('summary'),flush=True)
        static.append(case)
        if angle==19.5:
            shore = data,frames
        if angle==PITCHES[3]:
            rising = data,frames
    require(all(c['reference']['current_errors']==0 for c in static),'Midline error')
    require(sum(c['reference']['inside']+c['reference']['outside'] for c in static)>=180,
            'Insufficient reliable geometric evidence')
    require(static[0]['removed']>0 and static[3]['added']>0,'Inactive extent corrections')
    moving = []
    for time,x,y,holes in ((17.,127,56,[(130,40),(131,40)]),(5.,80,62,[(78,40),(77,40)])):
        data = view(runner,src,20.,time)
        frames,case = pair(runner,roots,hashes,data,light,WAVE)
        ref = classify(data,x,y)
        print('Wave',time,case,ref,flush=True)
        native = data['textures']['colortex0'][y][x]
        require(frames[0][y][x]==native!=frames[1][y][x],'Expected newly supported reflection')
        require(ref['reliable'] and ref['physical_inside'] and ref['missing']==holes,
                'Probe does not cross the expected gap')
        case.update(seconds=time,probe=[x,y],reference=ref,linear_rgba=frames[1][y][x])
        if time==17.:
            wave = data,frames,holes
        moving.append(case)
    data,frames = shore
    shifted = moved_bank(runner,data,frames[1])
    # Zero light records must not erase rays near a roof or disabled map.
    empty = [('shadowcolor0',[[(0.,0.,0.,1.)]*len(row) for row in light[0][1]],'R32F')]+light[1:]
    require(draw(runner,data,empty,FLAT)==frames[0],'Lost existing reflection without a light witness')
    require(draw(runner,data,light,dict(FLAT,WATER_LAKE_GUARD=0))==frames[0],'Disabled guard changed')
    data,frames,holes = wave
    guards = blocked(runner,data,light,WAVE,127,56,holes)
    # The same lake evidence moves one texture slot when caustics are on.
    moved = [('shadowcolor0',[[(0.,)*4]],'RGBA16'),('shadowcolor1',*light[0][1:])]+light[1:]
    require(draw(runner,data,moved,dict(WAVE,WATER_CAUSTICS=1))==frames[1],'Caustic attachment route')
    data,frames = rising
    require(frames[0][60][96]==data['textures']['colortex0'][60][96]!=frames[1][60][96],
            'No new shallow rising probe')
    guards.extend(blocked(runner,data,light,FLAT,96,60,[(96,40)]))
    require(hashes=={k:bind(p) for k,p in roots.items()},'Shader change')
    return dict(ok=True,scope=__doc__,baseline_sha256=hashes['baseline'],shader_sha256=hashes['candidate'],
                graphics=runner.gl,flat=FLAT,wave=WAVE,static=static,moving=moving,guards=guards,
                shifted=shifted,empty_light_identical=True,guard_off_identical=True,
                caustic_route_identical=True,queries_per_timed_case_per_version=64)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    old = args.baseline.resolve(strict=True)
    require(not args.report.exists() and all(t not in args.report.resolve().parents for t in (old,gpu.SHADERS)),
            'Choose a fresh report outside the shader pack')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-extent-') as tmp:
        result = run(timer(Path(tmp),args.cxx),old,gpu.SHADERS)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
