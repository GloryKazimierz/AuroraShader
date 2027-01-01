"""Time near-horizon analytic water on the two registered crop positions.

One synthetic 256 x 64 plane. Each revision sees the same uniforms, textures
and targets within a pair. Both composite1 runs use the candidate's normals
to isolate the glint code. GL_TIME_ELAPSED includes only the draw. No host
transfers, final display or Iris scheduling. Clocks and shared GPU load vary.
These small draws cannot establish gameplay cost or frame rate.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import analytic_crops as crops
from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require


def run(runner, trees, *, sunset=False):
    require(set(trees)=={'baseline','candidate'},'Need two named shader revisions')
    original = gpu.SHADERS
    try:
        return _run(runner, trees, sunset)
    finally:
        bind(original)


def _run(runner, trees, sunset):
    hashes = {key:bind(tree) for key,tree in trees.items()}
    require(len(set(hashes.values()))==2,'Compare distinct shader revisions')
    vertex = crops.plane_vertex(runner)
    base = crops.bench.make_scene(0.,16,16)['uniforms']
    cases = {}
    for offset in (0,1):
        uniforms = crops.camera(base,.5,offset)
        records, capture, resolve = {}, {}, {}
        for key,tree in trees.items():
            require(bind(tree)==hashes[key],'Changed capture shaders')
            runner.draws = []
            pair = vertex,runner.pair('gbuffers_water',crops.OPTIONS)[1]
            records[key] = crops.capture(runner,pair,uniforms)
            require(len(runner.draws)==1,'Expected one capture')
            capture[key] = (*runner.draws[0],pair)
        surface = records['candidate']
        require(all(0.<a[3]==b[3]<1. for s,t in zip(surface,records['baseline'])
                    for a,b in zip(s,t)), 'Changed capture depth')
        for key,tree in trees.items():
            require(bind(tree)==hashes[key],'Changed resolve shaders')
            runner.draws = []
            pair = runner.pair('composite1',crops.OPTIONS)
            final = runner.pair('final',crops.OPTIONS)
            crops.display(runner,pair,final,surface,uniforms)
            require(len(runner.draws)==2,'Expected resolve followed by final')
            resolve[key] = (*runner.draws[0],pair)
        for stage,draws in (('gbuffers_water',capture),('composite1',resolve)):
            name = f'{stage}-{offset}'
            signatures = {k:sha256(pixels.read_bytes()).hexdigest() for k,(_,pixels,_) in draws.items()}
            if sunset and stage=='gbuffers_water':
                require(len(set(signatures.values()))==1,'Solar energy changed the captured surface')
                continue
            require(len(set(signatures.values()))==2,'Missing analytic change in '+name)
            timing = measure(runner,draws,name)
            cases[name] = dict(timing,stage=stage,offset_rows=offset,output_sha256=signatures)
            print(name,timing['summary'],flush=True)
    require(hashes=={key:bind(tree) for key,tree in trees.items()},'Shader trees changed')
    return dict(ok=True,scope=__doc__,graphics=runner.gl,viewport=[crops.W,crops.H],
                shader_sha256=hashes['candidate'],baseline_sha256=hashes['baseline'],
                eye_m=.5,time_s=17.375,options=crops.OPTIONS,warmups_per_run=16,
                queries_per_version_per_case=64,shared_capture='candidate',cases=cases)


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sunset',action='store_true',
                        help='Require identical captures and time only the low sun resolve')
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    trees = dict(baseline=args.baseline.resolve(strict=True),candidate=args.shaders.resolve(strict=True))
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t not in path.parents for t in trees.values()),
            'Use a new report outside both shader trees and an installed compiler')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='analytic-timing-') as tmp:
        result = run(timer(Path(tmp),args.cxx),trees,sunset=args.sunset)
        if args.sunset:
            result.update(solar_elevation_deg=3.,capture_identical=True)
    with path.open('x',encoding='utf8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')


if __name__=='__main__':
    main()
