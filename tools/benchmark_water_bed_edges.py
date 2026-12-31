"""Isolate the cost of stepped refraction using paired GPU draws.

Every variant uses the same input textures within a scene. The two
subtractions are temporary in-memory controls, never pack options.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import bed_fixture as bed
from benchmark_water_current import CaptureTimer, measure
import compile_glsl as glsl
from render_water_bench import finite_image
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_stepped import FORMATS, OPTIONS, prepare_tiles
from validate_gpu_water_transport import slab_scene


def controls():
    full = glsl.expand(gpu.SHADERS/'composite1.fsh')
    # Never run these deletions on disk. Keep the centre check, the input
    # vetoes and the final fit. Limit substitution to this exact function.
    def replace_block(start,end,replacement):
        require(full.count(start)==1,'Missing or ambiguous stepped block')
        lo = full.index(start)
        hi = full.index(end,lo)
        return full[:lo]+replacement+full[hi:]

    return {
        'full': full,
        'centred_only': replace_block('    if (reason==5 || !fit.filterable) {',
                                       '    vec3 normal = dot(fit.normal',
                                       '    if (reason==5 || !fit.filterable) return false;\n'),
        'without_fade': replace_block('    float supportX = waterBedSupport(',
                                      '    if (confidence<=0.0)', '')
    }


def compare(runner, scene, label, variants):
    width,height = scene['width'],scene['height']
    tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
    inputs = [(n,tex[n],FORMATS[n]) for n in tex]
    optional = list(tex)+[u[0] for u in scene['uniforms']]
    pairs,images,hashes = {},{},{}
    for name,src in variants.items():
        pair = runner.pair('composite1',dict(OPTIONS,WATER_REFRACTION=4),wrapper=src)
        image = runner.render(name,pair,width,height,inputs,scene['uniforms'],
                              storage='RGBA16F',optional=optional)
        require(finite_image(image),'Invalid HDR image')
        pairs[name] = (*runner.draws[-1],runner.sources)
        images[name] = image
        hashes[name] = sha256(pair[1].read_bytes()).hexdigest()
    require(len(set(hashes.values()))==len(variants),'Identical shader source')
    result = dict(size=[width,height],source_sha256=hashes,controls={})
    for name in variants:
        if name=='full':
            continue
        changed = 0
        for row,other in zip(images['full'],images[name]):
            for a,b in zip(row,other):
                require(a[3]==b[3],'Alpha changed')
                changed += a!=b
        require((changed==0)==(label=='flat'),'Unexpected control coverage')
        times = measure(runner,dict(baseline=pairs['full'],candidate=pairs[name]),label+'-'+name)
        summary = times['summary']
        ratio = summary['candidate']['median_us']/summary['baseline']['median_us']
        print(label,name,changed,summary,flush=True)
        result['controls'][name] = dict(changed_hdr_pixels=changed,median_ratio=ratio,timing=times)
    return result


def run(runner):
    variants = controls()
    cases = {}
    for name in ('flat','wall','reverse','steep'):
        if name=='flat':
            scene = slab_scene(320,192,depth=1.8,pitch=42.)
        else:
            scene = bed.terrace_scene(320,192,pitch=62. if name=='steep' else 42.,
                                      waves=.07,near_shelf=name=='reverse')
        cases[name] = compare(runner,scene,name,variants)
    return cases


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    require(not dest.exists() and gpu.SHADERS not in dest.parents,'Use a fresh path outside shaders')
    digest = gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-bed-cost-') as temp:
        runner = timer(Path(temp),args.cxx)
        runner.draws = []
        results = run(runner)
        report = dict(ok=True,shader_sha256=digest,graphics=runner.gl,scenes=results,
                      scope=__doc__,baseline='full',candidate='control named in each pair')
    require(digest==gpu.shader_digest(),'Shader files changed')
    with dest.open('x',encoding='utf8',newline='\n') as f:
        json.dump(report,f,allow_nan=False,indent=2)
        f.write('\n')


if __name__=='__main__':
    main()
