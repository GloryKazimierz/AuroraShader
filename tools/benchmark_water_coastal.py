"""Time the shipped Coastal composite and two feature controls on a visible flat shore."""
import argparse
import json
import math
from pathlib import Path
import statistics
import struct
import tempfile

from benchmark_water_refraction import compare_files, setup
from compile_glsl import ROOT
from validate_gpu import Runner, quote, require, shader_digest, write_text
from validate_gpu_water_transport import FORMATS
from validate_settings_profiles import load_profiles


def add_bank(paths, width, height):
    # Turn the left eighth into paired opaque land at the adjoining water's level.
    bank = width // 8
    names = ('colortex0', 'colortex5', 'colortex6', 'colortex7', 'colortex8', 'depthtex1')
    with paths['depthtex0'].open('rb') as front:
        streams = {name: paths[name].open('r+b') for name in names}
        try:
            for y in range(height):
                offset = y * width * 16
                front.seek(offset)
                ground = front.read(bank * 16)
                for name, f in streams.items():
                    f.seek(offset)
                    if name in ('depthtex1', 'colortex6'):
                        f.write(ground)
                    else:
                        rgba = (.42, .33, .19, 1.) if name in ('colortex0','colortex5') else (0.,)*4
                        f.write(struct.pack('<4f', *rgba) * bank)
        finally:
            for f in streams.values():
                f.close()


def run(scratch, width, height, compiler):
    runner = Runner(scratch, compiler)
    uniforms, paths = setup(scratch, width, height, depth=1.5, pitch=55.)
    add_bank(paths, width, height)
    tex = []
    for name, path in paths.items():
        fmt = 'RGBA16F' if name=='colortex0' else FORMATS[name]
        tex.append(f'texture {quote(name)} {width} {height} {fmt} {quote(path)}')
    shadow = scratch / 'open-sky-shadow.raw'
    with shadow.open('xb') as stream:
        row = struct.pack('<4f',1.,0.,0.,1.) * 2048
        for _ in range(2048):
            stream.write(row)
    tex.append(f'texture "shadowtex1" 2048 2048 R32F {quote(shadow)}')
    u = {name:(kind, values) for name,kind,values in uniforms}
    up = u['upPosition'][1]
    light = tuple(2. * up[2] * value - (axis==2) for axis,value in enumerate(up))
    u['sunPosition'] = u['shadowLightPosition'] = ('f3',light)
    u.update(frameTimeCounter=('f1',(17.,)), frameTime=('f1',(1/60.,)), moonPhase=('i1',(0,)),
             viewWidth=('f1',(width,)), viewHeight=('f1',(height,)))
    for name, scale in (('shadowProjection',1/32.), ('shadowModelView',1.)):
        u[name] = ('m4',[1. if i==15 else scale if i in (0,5,10) else 0. for i in range(16)])
    uniform_lines = [f'uniform {quote(name)} {kind} '+ ' '.join(map(str,values)) for name,(kind,values) in u.items()]
    profile = dict(load_profiles(ROOT)['WATER_MEDIUM'],IRIS_FEATURE_PER_BUFFER_BLENDING=True)
    outputs, measurements = [], {}
    for label, override in (('transport', dict(WATER_FOAM=0,WATER_CELESTIAL_GLINT=0)),
                            ('with_glints', dict(WATER_FOAM=0)), ('coastal', {})):
        pair = runner.pair('composite1', dict(profile, **override))
        output, spec = scratch / (label+'.raw'), scratch / (label+'.txt')
        write_text(spec, '\n'.join(['shaders {} {}'.format(*map(quote,pair)),
                  f'target {width} {height} RGBA16F {quote(output)}', *tex, *uniform_lines])+'\n')
        result = runner.call('--time-render', spec)
        ms = [v / 1e6 for v in result['gpu_nanoseconds']]
        require(len(ms)==25 and all(math.isfinite(v) and v>0 for v in ms), 'Invalid GL timer')
        measurements[label] = dict(median_ms=statistics.median(ms), p95_ms=sorted(ms)[23], samples_ms=ms)
        outputs.append(output)
    for index, label in enumerate(('with_glints','coastal'),start=1):
        proof=compare_files(outputs[index-1],outputs[index],width,height)
        require(proof['changed_rgb_pixels']>0 and proof['max_alpha_difference']==0., label+' did not contribute')
        measurements[label]['image_change_from_preceding_case']=proof
    return runner.gl, measurements


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',required=True,type=Path)
    p.add_argument('--cxx', default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    target=(ROOT / args.report).resolve()
    require(ROOT.resolve() in target.parents and not target.exists(), 'Use a fresh project report path')
    before=shader_digest()
    width,height=1280,720
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-coast-timer-') as tmp:
        gl,metrics=run(Path(tmp),width,height,args.cxx)
    require(before==shader_digest(), 'Shader changed during measurement')
    record=dict(ok=True,shader_sha256=before,gl=gl,width=width,height=height,water_fraction=.875,
                warmup=6,samples=25,measurements=metrics,
                scope='Actual Coastal profile composite1 with a flat authored shore, open shadow map, and synthetic capture. '
                'Excludes water capture, ripples, shadow production, postprocessing and the game. Shared GPU window.')
    with target.open('x',encoding='utf8') as f:json.dump(record,f,indent=2,allow_nan=False)
    print({key:round(value['median_ms'],3) for key,value in metrics.items()})
