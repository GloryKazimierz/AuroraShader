"""Water highlights with the sky, reflected shore and exposure held to one setup.

Render exactly the same lake for the two revisions at each angle. These are
synthetic frames with native water, bloom and display. The sun angle changes,
but fog color and the authored opaque lighting are fixed. Shadows are off.
"""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import analytic_sunset as inlet
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import solar_elevation
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree


REFERENCE = '1b500b16ed67b4d94fb1d6e9d809d4e30c226ef0'
ELEVATIONS = (3,5,8,15,25)


def frames(runner,trees,dest):
    scene = inlet.make_scene(4.,shelf=False)
    vertex = inlet.vertex_file(runner)
    result = {}
    for angle in ELEVATIONS:
        uniforms = inlet.setup(scene,angle,16.)
        pictures = {}
        for key in ('baseline','candidate'):
            tree = trees[key]
            bind(tree)
            hdr,image,_ = inlet.render(runner,tree,scene,vertex,uniforms,False)
            path = dest/f'solar-{key}-{angle}.png'
            inlet.bench.png(path,image)
            pictures[key] = (hdr,image,path)
        before,a,left = pictures['baseline']
        after,b,right = pictures['candidate']
        # Count only paired changes. The HDR test excludes haze spread
        # from the later bloom filter and requires the same surface.
        touched = 0
        for j,(u,v) in enumerate(zip(before,after)):
            for i,(p,q) in enumerate(zip(u,v)):
                if p==q:
                    continue
                require(scene['mask'][j][i][0] and p[3]==q[3] and all(x>=y for x,y in zip(p,q)),
                        'Unexpected change outside sun attenuation')
                touched += 1
        delta = [max(abs(x-y) for x,y in zip(s,t)) for row,other in zip(a,b)
                 for s,t in zip(row,other)]
        require(touched and max(delta)>0,'Expected a visible sunset')
        result[str(angle)] = dict(files={p.name:inlet.sha256(p.read_bytes()).hexdigest() for p in (left,right)},
                                  water_pixels=scene['water_pixels'],changed_hdr=touched,
                                  changed_display=sum(d>0 for d in delta),peak_display=max(delta),
                                  above_eight=sum(d>8 for d in delta))
        print('Elevation',angle,result[str(angle)],flush=True)
    return result


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    current = gpu.SHADERS
    dest = args.output.resolve()
    require(not dest.exists() and current not in dest.parents,'Choose fresh output outside shaders')
    dest.mkdir()
    try:
        with TemporaryDirectory(dir=dest,prefix='solar-') as temp:
            work = Path(temp)
            revision,base = archived_tree(work,REFERENCE)
            trees = dict(baseline=base/'shaders',candidate=current)
            with sequence(work,args.cxx) as runner:
                result = solar_elevation.compare(runner,trees)
                result.update(reference_commit=revision,gl=runner.gl,scene=__doc__,
                              size_px=[inlet.W,inlet.H],pitch_deg=4.,bearing_deg=16.,
                              frames=frames(runner,trees,dest))
                for key,path in trees.items():
                    require(bind(path)==result['shader_sha256'][key],'Changed shader inputs')
    finally:
        bind(current)
    result['ok'] = True
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
