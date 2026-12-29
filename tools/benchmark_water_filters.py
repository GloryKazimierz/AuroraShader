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


def test(timer, roots):
    hashes = {k:bind(path) for k,path in roots.items()}
    require(len(set(hashes.values()))==2,'Compare distinct shader trees')
    pool = slab_scene(192,108,2.,55.,block=.5,sun_cosine=.4)
    pool['textures']['colortex9'] = [[(((x+3*y)%16)/16.,0.,0.,1.) for x in range(192)] for y in range(108)]
    results = {}
    for index,(name,scene,settings) in enumerate((
            ('bank',fixture(720,2.,.1,0.,wall=True),windows.OPTIONS),
            ('planar',pool,dict(WATER_REFRACTION=1)),
            ('dispersion',pool,dict(WATER_REFRACTION=3)))):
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
        if name!='bank':
            require(changed>100,'Refraction missing')
        result = measure(timer,draws,'cost'+str(index))
        result.update(size=[scene['width'],scene['height']],overrides=settings,changed=changed)
        results[name] = result
        print(name,changed,result['summary'],flush=True)
    require(hashes=={k:bind(path) for k,path in roots.items()},'Tree changed')
    return dict(ok=True,scope=__doc__,baseline_sha256=hashes['baseline'],
                shader_sha256=hashes['candidate'],graphics=timer.gl,
                queries_per_version_per_case=64,cases=results)


def main(timer=CaptureTimer):
    p = argparse.ArgumentParser(description=__doc__)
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
        data = test(timer(Path(tmp),args.cxx),roots)
    with path.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
