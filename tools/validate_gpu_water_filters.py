"""Regression checks for filtered optical endpoints. Synthetic native OpenGL."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_caustics as caustics
import validate_gpu_water_refraction as refraction
import validate_gpu_water_reflection_stability as stability
import validate_gpu_water_silhouette as silhouette
import validate_gpu_water_ssr_limits as limits
from validate_gpu_water_transport import resolve_tests


def check(runner, tree):
    data = {}
    data['silhouette'] = silhouette.measure(runner,tree,silhouette.fixture())
    require(all(r['max_rgb_error']<.0002 and r['peak_red_step']<.71
                for r in data['silhouette']['cases']),'Lost silhouette filtering')
    data['limits'] = limits.measure(runner,tree)
    limits.check(data['limits'])
    for key,fn in (('footprint',stability.footprint_tests),
                   ('combined',caustics.combined_tests),
                   ('refraction',refraction.refraction_tests),
                   ('transport',resolve_tests)):
        data[key] = fn(runner)
        print('PASS',key,flush=True)
    return data


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    digest = gpu.shader_digest()
    tree = gpu.SHADERS
    path = args.report.resolve()
    require(not path.exists() and tree not in path.parents,'Use a fresh report outside the pack')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='water-edges-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            result = check(runner,tree)
    require(digest==gpu.shader_digest(),'Shader tree changed')
    data = dict(ok=True,scope=__doc__,shader_sha256=digest,graphics=runner.gl,results=result)
    with path.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
