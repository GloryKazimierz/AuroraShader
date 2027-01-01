"""Paired timing of the wind resolve on a fixed 96 x 144 water crop.

Both programs use a matching surface captured by gbuffers_water. Only the
resolve draw is timed. A low sun exercises the bypass. Two higher angles
exercise the ripples. These timings exclude capture, uploads and display.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer, measure
from render_water_shore_breakup import bind
import solar_motion as motion
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree
from validate_gpu_water_wind import REFERENCE


def timings(runner,trees):
    vertex = motion.crops.plane_vertex(runner)
    rows = {}
    for angle in (5,15,25):
        pitch = max(15,angle)
        draws,records,outputs = {},{},{}
        for label,tree in trees.items():
            bind(tree)
            runner.draws = []
            pairs = motion.programs(runner,vertex,1)
            motion.draw(runner,pairs,pitch,motion.TIMES[0],light_altitude=angle)
            require(len(runner.draws)==3,'Expected capture, resolve and final')
            records[label],outputs[label] = [sha256(p.read_bytes()).hexdigest()
                                             for _,p in runner.draws[:2]]
            draws[label] = (*runner.draws[1],pairs[1])
        require(len(set(records.values()))==1,'Mismatched surface records')
        require((len(set(outputs.values()))==1)==(angle==5),'Unexpected directional response')
        timing = measure(runner,draws,'wind-'+str(angle))
        rows[str(angle)] = dict(pitch_deg=pitch,timing=timing,surface_sha256=records,resolve_sha256=outputs)
        print(angle,timing['summary'],flush=True)
    return rows


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    current = gpu.SHADERS
    dest = args.report.resolve()
    require(not dest.exists() and current not in dest.parents,'Choose a new report outside shaders')
    try:
        with tempfile.TemporaryDirectory(dir=dest.parent,prefix='wind-cost-') as tmp:
            work = Path(tmp)
            revision,previous = archived_tree(work,REFERENCE)
            trees = dict(baseline=previous/'shaders',candidate=current)
            hashes = {key:bind(tree) for key,tree in trees.items()}
            runner = timer(work,args.cxx)
            cases = timings(runner,trees)
            require(hashes=={key:bind(tree) for key,tree in trees.items()},'Shader inputs changed')
            result = dict(ok=True,scope=__doc__,gl=runner.gl,shader_sha256=hashes,
                          reference_commit=revision,viewport=[motion.W,motion.H],
                          eye_m=motion.EYE,time_s=motion.TIMES[0],cases=cases)
    finally:
        bind(current)
    with dest.open('x',encoding='utf8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')


if __name__=='__main__':
    main()
