"""Recover an underwater reflection only with a matching light-space top.

192 x 128 synthetic open pool. Production shadow shader plus a depth readback,
single-layer water fragment adapter and production composite1. Timings cover
only composite1, with identical textures for both versions.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon import OPTIONS, tag
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_horizon_shadow import make_scene, DEFECTS
from validate_gpu_water_transport import BASE_OPTIONS, FORMATS


SETTINGS = dict(BASE_OPTIONS, **OPTIONS)
SETTINGS.update(WATER_LAKE_GUARD=1,WATER_CAUSTICS=0,SHADOWS_ENABLED=True)


def draw(runner,scene,light,options=SETTINGS):
    args = [(n,img,FORMATS[n]) for n,img in scene['textures'].items()]+light
    uniforms = scene['uniforms']
    return runner.render('Horizon',runner.pair('composite1',options),192,128,args,uniforms,
                         optional=[n for n,_,_ in uniforms+args])


def timed_pair(runner,paths,hashes,scene,lights,label):
    frames,draws = {},{}
    runner.draws = []
    for name,path in paths.items():
        require(bind(path)==hashes[name],'Changed shader tree')
        frames[name] = draw(runner,scene,lights)
        draws[name] = (*runner.draws[-1],runner.sources)
    before,after = frames.values()
    changed = 0
    for y,row in enumerate(after):
        for x,q in enumerate(row):
            p = before[y][x]
            native = scene['textures']['colortex0'][y][x]
            require(all(map(math.isfinite,p+q)) and p[3]==q[3]==native[3],'Nonfinite or changed alpha')
            if p!=q:
                cosine = sum(i*j for i,j in zip(scene['up'],scene['rays'][y][x]))
                require(p==native and tag(scene,x,y)==(1,0,255,1) and
                        1.333**2*(1.-cosine*cosine)>1.,'Changed supported path or invalid exit')
                changed += 1
    require((changed>0)==(label=='gap'),'Unexpected horizon response')
    result = measure(runner,draws,label)
    result.update(changed=changed,probe_before=before[60][96],probe_after=after[60][96])
    print(label,changed,result['summary'],flush=True)
    return result,after


def run(runner,old,tree):
    paths = dict(baseline=old,candidate=tree)
    hashes = {k:bind(p) for k,p in paths.items()}
    require(len(set(hashes.values()))==2,'Distinct shader trees required')
    runner.draws = []
    scene,lights = make_scene(runner)
    data = capture(runner,scene,SETTINGS)
    native = data['textures']['colortex0']
    require(tag(data,96,40)==(0,0,0,0) and tag(data,96,41)==(1,0,0,4),
            'Need empty final cell beside a captured grazing sample')
    gap,expected = timed_pair(runner,paths,hashes,data,lights,'gap')
    for x in (95,96):
        require(expected[60][x]!=native[60][x],'Missing verified central lane')
    # Only the right-hand cell in the shadow mesh changes. No camera buffer
    # changes, not even at the missing tile itself.
    defects = {}
    for defect in DEFECTS[1:]:
        _,modified = make_scene(runner,defect=defect)
        frame = draw(runner,data,modified)
        hits = sum(p!=q for a,b in zip(frame,expected) for p,q in zip(a,b))
        print(defect,hits,frame[60][95],frame[60][96],flush=True)
        require(frame[60][96]==native[60][96] and frame[60][95]==expected[60][95],
                'Crossed invalid tile or lost the adjacent lane: '+defect)
        for y,row in enumerate(frame):
            for x,p in enumerate(row):
                require(p==expected[y][x] or (x>=96 and p==native[y][x]),'Unrelated reflection changed')
        defects[defect] = hits
    from validate_gpu_water_horizon_shadow import _pool
    control = _pool(-19.5,.017)
    control['uniforms'].extend(u for u in data['uniforms'] if u[1]=='m4' and u[0].startswith('shadow'))
    regular = capture(runner,control,SETTINGS)
    retained,other = timed_pair(runner,paths,hashes,regular,lights,'retained')
    require(other[62][96]!=regular['textures']['colortex0'][62][96],'Inactive screen-space control')
    extra = guards(runner,data,lights,expected)
    require(hashes=={k:bind(p) for k,p in paths.items()},'Changed shaders')
    return dict(ok=True,scope=__doc__,baseline_sha256=hashes['baseline'],shader_sha256=hashes['candidate'],
                graphics=runner.gl,settings=SETTINGS,size=[192,128],immersion_m=.017,probe=[96,60],
                queries_per_version_per_case=64,cases=dict(gap=gap,retained=retained),
                defects=defects,**extra)


def guards(runner,data,lights,expected):
    native = data['textures']['colortex0']
    blocked = []
    for label,key,y,replacement in (
            ('layer','colortex8',40,(1.,0.,0.,0.)),
            ('damaged','colortex7',40,(0.,0.,0.,.5)),
            ('late','depthtex0',40,(.5,0.,0.,1.)),
            ('early','colortex9',40,(-1.,0.,0.,1.)),
            ('wrong snapshot','colortex6',40,(.7,0.,0.,1.)),
            ('absent scene','colortex5',40,(0.,)*4),
            ('missing earlier sample','colortex8',41,(0.,)*4),
            ('occluded receiver','colortex8',16,(1.,0.,0.,0.))):
        row = data['textures'][key][y]
        keep,row[96] = row[96],replacement
        out = draw(runner,data,lights)
        row[96] = keep
        require(out[60][96]==native[60][96] and out[60][95]==expected[60][95],label)
        blocked.append(label)
    # Raise only the last observed top by 1 mm along the same screen ray.
    # It still has a valid owner and matching final depth, but now disagrees
    # with the exit and with the independently measured lake.
    fields = data['textures']
    orig = [fields[k][41][96] for k in ('depthtex0','colortex7')]
    raised = 128./(128.-.05)*(1.-.05*sum(a*b for a,b in zip(data['up'],(1./128.,-22.5/64.,-1.)))/.018)
    require(.9679<raised<.9681,'Expected a 1 mm height change')
    fields['depthtex0'][41][96] = (raised,0.,0.,1.)
    fields['colortex7'][41][96] = orig[1][:3]+(raised,)
    frame = draw(runner,data,lights)
    fields['depthtex0'][41][96],fields['colortex7'][41][96] = orig
    require(frame[60][96]==native[60][96] and frame[60][95]==expected[60][95],'Mismatched screen level')
    blocked.append('1 mm screen step')
    for key,value in (('WATER_LAKE_GUARD',0),('SHADOWS_ENABLED',False),('WATER_SCREEN_REFLECTIONS',0)):
        frame = draw(runner,data,lights,dict(SETTINGS,**{key:value}))
        require(frame[60][96]==native[60][96],'Bypass '+key)
        blocked.append(key)
    # Caustics reserve shadowcolor0. Check the redirected lake sampler with
    # the same measured identity and a deliberately empty caustic map.
    moved = [('shadowcolor0',[[(0.,)*4]],'RGBA16'),('shadowcolor1',*lights[0][1:])]+lights[1:]
    frame = draw(runner,data,moved,dict(SETTINGS,WATER_CAUSTICS=1))
    require(frame==expected,'Wrong light attachment when caustics are enabled')
    bad = [lights[0],('shadowtex0',lights[2][1],'R32F'),lights[2]]
    require(draw(runner,data,bad)[60][96]==native[60][96],'Stale light depth')
    blocked.append('stale light depth')
    errors = []
    from validate_gpu_water_horizon_shadow import floor_probe
    for y in (58,60,62,63):
        for x in (95,96):
            ref = floor_probe(x,y,native[y][x])
            errors.append(max(abs(a-b) for a,b in zip(expected[y][x],ref)))
    require(max(errors)<.000002,'FP64 floor mismatch')
    return dict(guards=blocked,caustic_routing_identical=True,floor_samples=len(errors),max_error=max(errors))


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    tree = gpu.SHADERS
    old = args.baseline.resolve(strict=True)
    require(not args.report.exists() and all(p not in args.report.resolve().parents for p in (tree,old)),
            'Choose a fresh output outside the shader trees')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-horizon-') as tmp:
        r = timer(Path(tmp),args.cxx)
        result = run(r,old,tree)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
