"""Render the 128-step pool lamp comparison at 1080 pixels tall."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_focal_plate import render
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_focal import frame, tiles
from validate_gpu_water_horizon_shadow import make_scene
from validate_gpu_water_lake_extent import FLAT
from validate_gpu_water_reach import sample
from water_horizon_reach import reach


def run(runner,old,tree):
    baseline,shader = bind(old),bind(tree)
    require(baseline!=shader,'Expected two revisions')
    region = reach(1080)
    x,y = region['x'],region['y']
    src,lights = make_scene(runner)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    data = frame(runner,matrices,1080,lamps=True)
    opts = dict(FLAT,WATER_REFLECTION_STEPS=128,WATER_TRACE_TILES=1)
    grid = tiles(runner,data,opts)
    output,probes = [],[]
    for path,digest in ((old,baseline),(tree,shader)):
        require(bind(path)==digest,'Shader changed')
        hdr = sample(runner,data,lights+grid,opts)
        raw = runner.render('Strip display',runner.pair('final'),64,1080,[('colortex0',hdr,'RGBA32F')])
        require(bench.finite_image(hdr) and bench.finite_image(raw),'Nonfinite readback')
        probes.append(hdr[y][x])
        output.append(raw)
    native = data['textures']['colortex0'][y][x]
    require(probes[0]==native!=probes[1],'Missing illuminated reflection')
    return output,dict(ok=True,baseline_sha256=baseline,shader_sha256=shader,scope=__doc__,
                       graphics=runner.gl,settings=opts,probe=region,fallback=native,
                       previous=probes[0],current=probes[1])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--plate',required=True,type=Path)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    old = args.baseline.resolve(strict=True)
    for dest in (args.report,args.plate):
        require(not dest.exists() and all(t not in dest.resolve().parents for t in (old,gpu.SHADERS)),
                'Choose new outputs outside both shader trees')
    require(args.report.resolve()!=args.plate.resolve(),'Provide separate report and plate paths')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-lamps-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            images,report = run(runner,old,gpu.SHADERS)
    report['plate_sha256'] = render(args.plate,*images)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
