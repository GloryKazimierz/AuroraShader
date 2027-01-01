"""Time a sloped water capture using native GPU queries on synthetic planes.

The crop uses the same controlled projection and water record as the visual
test. Full-screen rasterization, no Iris scheduling, downstream passes or FPS.
Linking, vertex setup, uploads and readbacks fall outside the draw queries.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

from benchmark_fft_lake_pan import Timer
from statistics import median
import render_water_diagonal as slope
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require


class CaptureTimer(Timer):
    def render(self, label, pair, *args, **kwargs):
        self.sources = pair
        return super().render(label, pair, *args, **kwargs)


def measure(runner, draws, label):
    # Each invocation draws A B B A sixteen times, then reads A. Swapping
    # roles checks both outputs against ordinary draws with the same inputs.
    groups = {name:[] for name in draws}
    runs = []
    for a,b in (('baseline','candidate'), ('candidate','baseline')):
        manifest, pixels, _ = draws[a]
        output = runner.scratch/(label+a+'.raw')
        spec = output.with_suffix('.txt')
        source = manifest.read_text('utf8')
        require(source.count(gpu.quote(pixels))==1,'Missing output path')
        gpu.write_text(spec,source.replace(gpu.quote(pixels),gpu.quote(output)))
        ns = runner.call('--time-render-pair',spec,*draws[b][2])['gpu_nanoseconds']
        require(len(ns)==64 and all(0<n<1e9 for n in ns),'Invalid timing samples')
        require(output.read_bytes()==pixels.read_bytes(),'Timed readback mismatch')
        for i,value in enumerate(ns):
            groups[(a,b,b,a)[i%4]].append(value)
        runs.append(dict(order=[a,b,b,a],gpu_ns=ns))
    summary = {}
    for name,values in groups.items():
        values.sort()
        require(len(values)==64,'Unequal sample counts')
        summary[name] = dict(median_us=median(values)/1000,p10_us=values[6]/1000,p90_us=values[56]/1000)
    return dict(summary=summary,runs=runs,timed_readbacks_match=True)


def run(runner, trees, harmonics=False, creek=False):
    vertex = runner.scratch/'slope.vert'
    gpu.write_text(vertex,slope.VERTEX)
    bindings = slope.bench.make_scene(90.)['uniforms']
    hashes = {v:bind(t) for v,t in trees.items()}
    require(hashes['candidate']!=hashes['baseline'],'Supply two distinct revisions')
    results = {}
    # The secondary angle puts both phase paths under load. The 1:3 case
    # samples the anchor and its immediate neighborhood on the raster plane.
    grades = [('1:3',slope.ASYMMETRIC),('1:6',(1/math.sqrt(1184),6/math.sqrt(1184)))]
    if harmonics or creek:
        grades = []
        headings = ((7,-1),(1,6),(-2,-1),(0,1)) if creek else ((-2,-1),(6,5),(1,6))
        for x,z in headings:
            k = math.sqrt(2.)/(8.*math.hypot(x,z))
            grades.append((f'{x}:{z}',(k*x,k*z)))
    for name, grade in grades:
        runner.draws = []
        draws, normal_hashes, disabled = {}, {}, {}
        for version, tree in trees.items():
            require(bind(tree)==hashes[version],'Changed input')
            if creek:
                _,disabled[version] = slope.capture(runner,vertex,bindings,.5,0,grade)
            pixels, signature = slope.capture(runner,vertex,bindings,.5,1,grade)
            draws[version] = (*runner.draws[-1],runner.sources)
            normal_hashes[version] = signature
            z = [p[3] for row in pixels for p in row]
            if version=='baseline':
                reference = z
                before = pixels
            else:
                require(z==reference,'Water depth changed')
        if creek:
            require(len(set(disabled.values()))==1,'Flow-off capture changed')
            error = max(abs(v-w) for a,b in zip(before,pixels) for x,y in zip(a,b)
                        for v,w in zip(x[:3],y[:3]))
        if creek and name=='-2:-1':
            # Weighting before the cosine sum can reorder FP32 products.
            # Keep the same component bound as the other flow probes.
            require(error<1e-6,'Oblique current changed')
        elif (harmonics and name=='1:6') or (creek and name=='0:1'):
            require(normal_hashes['baseline']==normal_hashes['candidate'],'Control changed '+name)
        else:
            require(len(set(normal_hashes.values()))==2,'No measurable flow change')
        result = measure(runner,draws,str(len(results)))
        result.update(normal_sha256=normal_hashes, depth_exact=True, slope=grade)
        if creek:
            result.update(max_normal_difference=error,flow_off_sha256=disabled)
        results[name] = result
        print(name,result['summary'],flush=True)
    require(hashes=={v:bind(t) for v,t in trees.items()},'Changed shaders')
    return dict(ok=True,shader_sha256=hashes['candidate'],baseline_sha256=hashes['baseline'],
                graphics=runner.gl,scope=__doc__,program='gbuffers_water.fsh',
                viewport=[slope.W,slope.H],options=dict(slope.OPTIONS,WATER_FLOW=1),
                seconds=.5,queries_per_version_per_angle=64,cases=results)


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--creek',action='store_true',help='Use two near-axis currents and oblique and axial controls')
    modes.add_argument('--harmonics',action='store_true',help='Use two oblique currents and a shallow control')
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    trees = dict(baseline=args.baseline.resolve(strict=True),candidate=args.shaders.resolve(strict=True))
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t not in path.parents for t in trees.values()),
            'Use a new report outside both shader trees and an installed compiler')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='slope-timing-') as tmp:
        result = run(timer(Path(tmp),args.cxx),trees,args.harmonics,args.creek)
    with path.open('x',encoding='utf8') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')


if __name__=='__main__':
    main()
