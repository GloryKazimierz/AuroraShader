"""Compare flat-water filtering with the last creek release on a local GL context."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree
import analytic_crops
import analytic_roughness
import analytic_exits


REFERENCE = '2f9371cdcca96c2e3b9513bf77885f5a06d8eff3'


def controls(runner, tree):
    bind(tree)
    import validate_gpu_water_glints as glints
    import validate_gpu_fft_glint_gate as fft
    import validate_gpu_water_glint_edge as edge
    import validate_gpu_fft_footprint as span
    import validate_gpu_water_harmonics as currents
    data = {}
    for label,test in [('projection',span.exercise),('glints',glints.glint_tests),
                       ('fft',fft.exercise),('foam',glints.foam_overlap_tests),
                       ('grazing',lambda r:edge.probe(r,tree)),('interactions',currents.interactions)]:
        print('Testing',label,flush=True)
        data[label] = test(runner)
    return data


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--sunset',action='store_true')
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Need fresh output outside shaders')
    dest.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=dest,prefix='draw-') as temp:
            work = Path(temp)
            revision,base = archived_tree(work,REFERENCE)
            trees = dict(baseline=base/'shaders',candidate=current)
            result = dict(reference_commit=revision,shader_sha256=gpu.shader_digest())
            with sequence(work,args.cxx) as runner:
                result['crops'] = analytic_crops.compare(runner,trees,dest)
                result['roughness'] = analytic_roughness.compare(runner,trees)
                result['inclines'] = analytic_exits.compare(runner,trees)
                result['controls'] = controls(runner,current)
                if args.sunset:
                    import analytic_sunset
                    result['sunset'] = analytic_sunset.compare(runner,trees,dest)
                for key,tree in trees.items():
                    require(bind(tree)==result['crops'][key]['shader_sha256']
                            ==result['roughness'][key]['shader_sha256'],'Shader inputs changed')
                require(gpu.shader_digest()==result['shader_sha256'],'Candidate changed')
                result.update(ok=True,gl=runner.gl,
                              scope='OpenGL synthetic scenes. No Minecraft play or frame timing.')
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as out:
        json.dump(result,out,indent=2,allow_nan=False)
        out.write('\n')


if __name__=='__main__':
    main()
