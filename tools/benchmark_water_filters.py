"""Time composite1 on a shallow bank and a high-contrast refracting pool.

Synthetic inputs on the local OpenGL driver. Each timing excludes uploads,
the planar tile producer, the final pass, readback and application overhead.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_level_bed import fixture, windows
from validate_gpu_water_transport import render_resolve, slab_scene


def pool_cases():
    from validate_gpu_water_underwater import finite_pool_scene
    # One seam in the middle of the screen and a level pool cost control.
    slab = slab_scene(192,108,1.,70.)
    yield 'level', slab, {}
    deep = slab_scene(192,108,2.,70.)
    for key, grid in slab['textures'].items():
        for row, other in zip(grid, deep['textures'][key]):
            row[96:] = other[96:]
    yield 'terrace', slab, {}
    for name,pitch in (('tilted',-20.),('vertical',-90.)):
        yield name, finite_pool_scene(192,128,pitch=pitch), dict(
            WATER_UNDERWATER=1, WATER_REFLECTION_STRENGTH=1., WATER_TRACE_TILES=0,
            WATER_SCREEN_REFLECTIONS=1, WATER_REFLECTION_STEPS=128, WATER_FOAM=0)


def clip_cases():
    from validate_gpu_water_clip_edge import OPTIONS, _pool
    from validate_gpu_water_underwater import finite_pool_scene
    for label,h in (("clipped",.0499),("midpoint",.05875),("full",.10)):
        yield label, _pool(.05,h), OPTIONS
    yield 'internal',finite_pool_scene(96,64,pitch=-5.,eye_height=-.04),dict(
        OPTIONS,WATER_REFLECTION_STRENGTH=1.,WATER_REFLECTION_STEPS=128)


def internal_cases():
    from validate_gpu_water_clip_edge import OPTIONS
    from validate_gpu_water_underwater import finite_pool_scene
    opts = dict(OPTIONS,WATER_REFLECTION_STRENGTH=1.,WATER_REFLECTION_STEPS=128)
    # Align the measured row exactly with the 53.50 mm axial probe.
    from validate_gpu_water_internal_edge import K
    for label,depth in (('grazing',.0535*K),('control',1.)):
        yield label,finite_pool_scene(96,64,pitch=-20.,eye_height=-depth),opts


def filter_cases():
    pool = slab_scene(192,108,2.,55.,block=.5,sun_cosine=.4)
    pool['textures']['colortex9'] = [[(((x+3*y)%16)/16.,0.,0.,1.) for x in range(192)] for y in range(108)]
    yield 'bank',fixture(720,2.,.1,0.,wall=True),windows.OPTIONS
    yield 'planar',pool,dict(WATER_REFRACTION=1)
    yield 'dispersion',pool,dict(WATER_REFRACTION=3)


def test(timer, roots, pools=False, clip=False, internal=False):
    hashes = {k:bind(path) for k,path in roots.items()}
    require(len(set(hashes.values()))==2,'Compare distinct shader trees')
    results = {}
    scenes = internal_cases() if internal else clip_cases() if clip else pool_cases() if pools else filter_cases()
    for index,(name,scene,settings) in enumerate(scenes):
        draws,images = {},{}
        timer.draws = []
        for label,path in roots.items():
            require(bind(path)==hashes[label],'Input tree changed')
            images[label] = render_resolve(timer,scene,settings)
            draws[label] = (*timer.draws[-1],timer.sources)
        a,b = images.values()
        require(windows.bench.finite_image(a) and windows.bench.finite_image(b),'Non-finite image')
        require(all(p[3]==q[3] for r,s in zip(a,b) for p,q in zip(r,s)),'Alpha changed')
        changed = sum(p!=q for r,s in zip(a,b) for p,q in zip(r,s))
        peak = max(abs(i-j) for r,s in zip(a,b) for p,q in zip(r,s) for i,j in zip(p,q))
        if internal:
            require(changed==(76 if name=='grazing' else 0),'Unexpected internal reflection change')
        elif clip:
            if name in ('full','clipped'):
                require(changed==0, 'Stable exit or fully clipped background changed')
            else:
                require(changed>100, 'Missing exit fade')
        elif name=='level':
            # This timer captures diagnostic FP32. The refraction suite checks
            # actual RGBA16F writes on the independent six-view flat controls.
            require(peak<=2.**-23,'Level pool radiance changed')
        elif name in ('vertical','terrace'):
            require(changed>0,'Pool correction missing')
        elif not pools and name!='bank':
            require(changed>100,'Refraction missing')
        result = measure(timer,draws,'cost'+str(index))
        result.update(size=[scene['width'],scene['height']],overrides=settings,changed=changed,max_fp32_difference=peak)
        results[name] = result
        print(name,changed,result['summary'],flush=True)
    require(hashes=={k:bind(path) for k,path in roots.items()},'Tree changed')
    scope = ('Synthetic level, stepped and underwater pools. Only composite1 GPU time. '
             'Excludes uploads, readbacks and the rest of the game.') if pools else __doc__
    if clip:
        scope = 'Synthetic camera near-plane views, composite1 GPU time only. No game scheduling.'
    if internal:
        scope = 'Synthetic close and distant internal reflections. Only composite1 GPU time.'
    return dict(ok=True,scope=scope,baseline_sha256=hashes['baseline'],
                shader_sha256=hashes['candidate'],graphics=timer.gl,
                queries_per_version_per_case=64,cases=results)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--internal',action='store_true',help='Time the internal reflection origin')
    group.add_argument('--clip',action='store_true',help='Time the near-plane exit fade')
    group.add_argument('--pool',action='store_true',help='Time above-water and submerged pool views')
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    roots = dict(baseline=args.baseline.resolve(strict=True),candidate=args.shaders.resolve(strict=True))
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t not in path.parents for t in roots.values()),
            'Use a fresh report outside the shader trees')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-water-edges-') as tmp:
        data = test(timer(Path(tmp),args.cxx),roots,args.pool,args.clip,args.internal)
    with path.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
