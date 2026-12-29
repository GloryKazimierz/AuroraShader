"""GPU visibility in a 64-pixel centre strip at constant vertical field of view.

These are presence checks on the raw resolve, not full-resolution benchmarks.
Each case reuses the actual water capture and independently rasterized light.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_horizon_capture import capture
from validate_gpu_water_horizon_shadow import _pool, make_scene
from validate_gpu_water_lake_extent import FLAT
from validate_gpu_water_transport import FORMATS
from water_horizon_reach import reach, HEIGHTS, IMMERSION, WIDTH


def sample(runner, data, lights, options):
    args = [(n,img,FORMATS[n]) for n,img in data['textures'].items()]+lights
    uniforms = data['uniforms']
    return runner.render('Reach',runner.pair('composite1',options),WIDTH,data['height'],
                         args,uniforms,optional=[n for n,_,_ in uniforms+args])


def sweep(runner):
    src,lights = make_scene(runner)
    matrices = [u for u in src['uniforms'] if u[1]=='m4' and u[0].startswith('shadow')]
    cases = []
    for height in HEIGHTS:
        case = reach(height)
        scene = _pool(-20.,IMMERSION,WIDTH,height)
        scene['uniforms'].extend(matrices)
        data = capture(runner,scene,FLAT)
        x,y = case['x'],case['y']
        native = data['textures']['colortex0'][y][x]
        case['fallback'] = native
        for limit in (64,128):
            img = sample(runner,data,lights,dict(FLAT,WATER_REFLECTION_STEPS=limit))
            out = img[y][x]
            require(out[3]==native[3],'Alpha changed')
            case['rgba_'+str(limit)] = out
            case['reflected_'+str(limit)] = out!=native
            print(height,limit,case['trace_steps'],case['footprint_cells'],out!=native,flush=True)
        cases.append(case)
    return cases


def summarize(digest,graphics,cases,backdrop):
    require(len(cases)==len(HEIGHTS),'Incomplete height sweep')
    for case in cases:
        for limit in (64,128):
            predicted = case['trace_weight_'+str(limit)]>0. and case['footprint_cells']<=128
            require(case['reflected_'+str(limit)]==predicted,'Unexpected budget visibility')
    return dict(ok=True,scope=__doc__,shader_sha256=digest,graphics=graphics,
                settings=FLAT,cases=cases,backdrop=backdrop)


def run(runner):
    import water_lake_backdrop
    digest = bind(gpu.SHADERS)
    backdrop = water_lake_backdrop.run(runner)
    cases = sweep(runner)
    require(bind(gpu.SHADERS)==digest,'Shader changed during sweep')
    return summarize(digest,runner.gl,cases,backdrop)


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    require(not args.report.exists() and gpu.SHADERS not in args.report.resolve().parents,
            'Choose a new report outside the shader tree')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-strip-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            result = run(runner)
    with args.report.open('x',encoding='utf8',newline='\n') as out:
        out.write(json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
