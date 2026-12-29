"""Measure production SSR traversal with an identical synthetic wall on both revisions.

Each draw issues one traceWaterSceneClassified query per output pixel. The
three equally wide bands project to near, middle and out-of-budget targets.
No tile early-out, water compositing, game geometry, driver scheduling by Iris,
or FPS estimate. These coherent, cache-friendly draws isolate fine traversal.
GL_TIME_ELAPSED covers the draw with two RGBA32F outputs, excluding uploads,
linking and readback. Other GPU work and device clock changes are uncontrolled.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from statistics import median
import struct
import tempfile

from benchmark_water_current import CaptureTimer, measure
import compile_glsl as glsl
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
import validate_gpu_water_ray_budget as rays

WIDTH,HEIGHT = 192,128
SPANS = {64:(22,46,74),128:(44,86,138)}
OPTIONS = dict(rays.OPTIONS,WATER_TRACE_TILES=0)


def queries(budget,diagonal):
    origins,targets,pixels = [],[],[]
    for j in range(HEIGHT):
        origins.append([])
        targets.append([])
        for i in range(WIDTH):
            span = SPANS[budget][i//64]
            sx,sy = (1 if i%64<32 else -1),(1 if j<64 else -1)
            x,y = 8.5+i%32,8.5+j%32
            x,y = (x if sx>0 else rays.SIZE-x),(y if sy>0 else rays.SIZE-y)
            # Four quadrants, both principal axes and a small angular nudge
            # that forces actual side-cell tests for the near-diagonal rays.
            dx,dy = (span,span+.1 if diagonal else 0.)
            if j%64>=32:
                dx,dy = dy,dx
            u,v = x+sx*dx,y+sy*dy
            origins[-1].append(rays.point(x,y,4.))
            targets[-1].append(rays.point(u,v,8.))
            pixels.append((int(u),int(v)))
    return [('rayFrom',origins,'RGBA32F'),('rayTo',targets,'RGBA32F')],pixels


def draw(runner,version,textures,pixels,budget,diagonal,equivalent=False):
    reach_budget = equivalent or version=='candidate'
    src = ('#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_optics_settings.glsl')+
           '\n'+glsl.expand(glsl.SHADERS/'lib/water_screen_reflection.glsl')+rays.PROBE)
    pair = runner.pair('composite1',dict(OPTIONS,WATER_REFLECTION_STEPS=budget),src)
    matrices = [('gbufferProjectionInverse','m4',matrix_uniform(rays.INVERSE)),
                ('gbufferProjection','m4',matrix_uniform(rays.PROJECTION))]
    runner.render(version,pair,WIDTH,HEIGHT,textures,matrices,
                  extra_targets=((1,1,'RGBA32F'),),capture_all=True)
    status = runner.last_output.read_bytes()
    data = Path(str(runner.last_output)+'.slot1').read_bytes()
    require(len(status)==len(data)==WIDTH*HEIGHT*16,'Lost records')
    bands = [dict(span_px=span,hits=0,exhausted=0,charged_steps=0) for span in SPANS[budget]]
    for i,(s,d) in enumerate(zip(struct.iter_unpack('<4f',status),struct.iter_unpack('<4f',data))):
        index = i%WIDTH//64
        hit = index==0 or (index==1 and (not diagonal or reach_budget))
        if hit:
            require(s[0]==1. and s[1:3]==pixels[i] and s[3]==1. and d[:3]==rays.WALL[:3],
                    f'{version} failed wall hit at {i}: {s}, {d}')
        else:
            require(s[0]==0. and s[3]==0. and d[:3]==(0.,0.,0.) and d[3]==budget,
                    f'{version} failed budget exhaustion at {i}: {s}, {d}')
        require(0<d[3]<=budget,'Invalid traversal charge')
        bands[index]['hits' if hit else 'exhausted'] += 1
        bands[index]['charged_steps'] += int(d[3])
    # The new counter measures reach, not fetches. A monotone walk can
    # cross at most N-1 boundaries per axis by the Nth unit of reach.
    charge = sum(b['charged_steps'] for b in bands)
    cap = 2*charge-WIDTH*HEIGHT if diagonal and reach_budget else charge
    return dict(bands=bands,processed_cell_upper_bound=cap,
                fragment_sha256=hashlib.sha256(pair[1].read_bytes()).hexdigest(),
                status_sha256=hashlib.sha256(status).hexdigest(),
                radiance_steps_sha256=hashlib.sha256(data).hexdigest())


def run(runner,trees,equivalent=False):
    hashes = {name:bind(tree) for name,tree in trees.items()}
    require(hashes['baseline']!=hashes['candidate'],'Use two distinct shader trees')
    wall = rays.scene('wall')
    cases = {}
    for budget in SPANS:
        for diagonal in (False,True):
            label = str(budget)+('_near_diagonal' if diagonal else '_axis')
            q,pixels = queries(budget,diagonal)
            runner.draws = []
            draws,outputs = {},{}
            for name,tree in trees.items():
                require(bind(tree)==hashes[name],'Changed shaders')
                outputs[name] = draw(runner,name,wall+q,pixels,budget,diagonal,equivalent)
                draws[name] = (*runner.draws[-1],runner.sources)
            for key in ('status_sha256','radiance_steps_sha256'):
                same = outputs['baseline'][key]==outputs['candidate'][key]
                require(same==(equivalent or not diagonal),
                        f'{label}: unexpected {key} equality ({same}), equivalent={equivalent}')
            result = measure(runner,draws,label)
            for version in draws:
                for suffix,key in (('','status_sha256'),('.slot1','radiance_steps_sha256')):
                    timed = runner.scratch/(label+version+'.raw'+suffix)
                    require(hashlib.sha256(timed.read_bytes()).hexdigest()==outputs[version][key],
                            f'{label}: timed {version} readback mismatch for {key}')
            for r in result['runs']:
                r['median_us'] = {name:median(n for i,n in enumerate(r['gpu_ns'])
                                             if r['order'][i%4]==name)/1000 for name in draws}
            med = result['summary']
            result.update(steps=budget,outputs=outputs,
                          median_ratio=med['candidate']['median_us']/med['baseline']['median_us'])
            cases[label] = result
            print(label,med,flush=True)
    require(hashes=={name:bind(tree) for name,tree in trees.items()},'Changed shaders')
    counts = ('Both step counters measure reach. ' if equivalent else
              'Baseline steps count processed cells. Candidate steps count reach. ')
    return dict(ok=True,scope=__doc__,graphics=runner.gl,baseline_sha256=hashes['baseline'],
                equivalent=equivalent,
                shader_sha256=hashes['candidate'],options=OPTIONS,wall_size=[rays.SIZE]*2,
                viewport=[WIDTH,HEIGHT],rays_per_draw=WIDTH*HEIGHT,
                draws_per_case_per_version=64,total_timed_rays=WIDTH*HEIGHT*len(cases)*2*64,
                timing='Each case uses both ABBA and BAAB, each with 16 warmup and 64 timed draws.',
                counts='Per draw. '+counts+'The processed-cell upper bound is not a hardware texture counter.',
                cases=cases)


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--equivalent',action='store_true',
                        help='Compare two reach-budget revisions. Require both outputs bit-identical.')
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    trees = dict(baseline=args.baseline.resolve(strict=True),candidate=args.shaders.resolve(strict=True))
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t not in path.parents for t in trees.values()),
            'Use a new report outside both shader trees and an installed compiler')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='ray-timer-') as tmp:
        result = run(timer(Path(tmp),args.cxx),trees,args.equivalent)
    with path.open('x',encoding='utf8') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')


if __name__=='__main__':
    main()
