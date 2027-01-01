"""Compare the high-sun shoulder against the same water with peak scaling only.

Use a fresh output directory for each study. Captures run on synthetic
geometry. The energy study integrates linear light in a finite view.
The phase, motion and sweep studies measure the display transform.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import analytic_sunset as inlet
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import solar_energy
import solar_motion
import solar_phases
import solar_sweep
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_wind import controls
from validate_iris_water_patch import archived_tree


REFERENCE = '158be0350304081fb9dc2882f276f080fc311d8f'
STUDIES = ('energy','phases','motion','sweep','inlet','controls')


def bay(runner,trees,dest):
    scene = inlet.make_scene(12.,shelf=False)
    vertex = inlet.vertex_file(runner)
    uniforms = inlet.setup(scene,35.,16.)
    files = {}
    pictures = {}
    for label,tree in trees.items():
        bind(tree)
        hdr,screen,_ = inlet.render(runner,tree,scene,vertex,uniforms,False)
        path = dest/f'balance-{label}-35.png'
        inlet.bench.png(path,screen)
        files[path.name] = sha256(path.read_bytes()).hexdigest()
        pictures[label] = (hdr,screen)
    a,left = pictures['baseline']
    b,right = pictures['candidate']
    changed = 0
    for j,(one,two) in enumerate(zip(a,b)):
        for i,(p,q) in enumerate(zip(one,two)):
            if p!=q:
                require(scene['mask'][j][i][0] and p[3]==q[3] and all(x<=y for x,y in zip(p,q)),
                        'Change outside the water highlight')
                changed += 1
    steps = [max(abs(x-y) for x,y in zip(p,q)) for src,dst in zip(left,right)
             for p,q in zip(src,dst)]
    require(0<changed<scene['water_pixels'] and max(steps)>0,'No visible glints')
    return dict(scope=inlet.__doc__,size=[inlet.W,inlet.H],elevation=35,pitch=12,bearing=16,
                files=files,water_pixels=scene['water_pixels'],changed_hdr=changed,
                changed_display=sum(v>0 for v in steps),peak_display=max(steps))


def study(name,runner,trees,dest):
    if name=='energy':
        return solar_energy.compare(runner,trees)
    if name=='phases':
        return solar_phases.compare(runner,trees,dest)
    if name=='motion':
        return solar_motion.compare(runner,trees,dest,angles=(25,30,35,55,75))
    if name=='sweep':
        return solar_sweep.compare(runner,trees,dest)
    if name=='inlet':
        return bay(runner,trees,dest)
    return dict(scope=__doc__,cases={str(s):controls(runner,trees,sun_degrees=35,strength=s)
                                     for s in (.6,1.)})


def verify(name,data):
    if name=='energy':
        require(data['off_and_surface_identical'] and
                all(r['ratios']['sum_rgb']>1. and r['ratios']['peak_red']<1.2 for r in data['rows']),
                'Lost light or excessive peak')
    elif name=='phases':
        old,new = (data['overall'][k] for k in ('baseline','candidate'))
        require(data['signs']['mean_red']['higher']==17 and
                new['clipped']['mean']<.001 and new['crest']['mean']>.7*old['crest']['mean'],
                'Check phase brightness, clipping and detail')
    elif name=='motion':
        old,new = (data[k]['angles'] for k in ('baseline','candidate'))
        require(old['25']['sha256']==new['25']['sha256'],'Low sun changed')
        for angle,r in new.items():
            require(r['frozen_exact'] and r['shift_peak']<=3 and r['step']['peak']<=48,
                    'Unstable glint at '+angle)
    elif name=='sweep':
        old,new = (data[k]['rows'] for k in ('baseline','candidate'))
        require(old[:5]==new[:5],'21 to 25 degree images changed')
        require(max(r['clipped'] for r in data['delta']['rows'])<.015 and
                data['delta']['steps']['mean_red']['max_abs']<7.,'Abrupt change during transition')


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study',choices=STUDIES,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Choose a new directory outside shaders')
    dest.mkdir()
    try:
        with TemporaryDirectory(dir=dest,prefix='balance-') as tmp:
            work = Path(tmp)
            revision,parent = archived_tree(work,REFERENCE)
            trees = dict(baseline=parent/'shaders',candidate=current)
            hashes = {label:bind(tree) for label,tree in trees.items()}
            require(revision==REFERENCE and len(set(hashes.values()))==2,'Invalid reference')
            with sequence(work,args.cxx) as runner:
                result = study(args.study,runner,trees,dest)
                verify(args.study,result)
                result.update(gl=runner.gl,ok=True,reference_commit=revision,shader_sha256=hashes)
            require(hashes=={label:bind(tree) for label,tree in trees.items()},'Shader inputs changed')
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False)
        stream.write('\n')


if __name__=='__main__':
    main()
