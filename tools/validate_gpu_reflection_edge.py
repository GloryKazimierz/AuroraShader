"""Compare water reflection stability and occlusion against the last stepped bed.

Synthetic OpenGL tests only. Timings cover composite1 in the lantern gallery.
The optional inlet replay uses production FFT inputs, bloom and final colour.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from benchmark_water_current import CaptureTimer
import reflection_edge_fixture
import reflection_edge_gallery
import reflection_edge_rays
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_iris_water_patch import archived_tree

REFERENCE = '3dbc280f64181789884db92c2a9e4b7f03641fdd'


def regression(runner, trees):
    """Preserve the existing rejection controls and ray classification."""
    import validate_gpu_water_silhouette as silhouette
    import validate_gpu_water_ssr_limits as limits
    import validate_gpu_water_reflection_stability as stable
    inputs = silhouette.fixture()
    controls = {}
    for name,tree in trees.items():
        bind(tree)
        result = limits.measure(runner,tree)
        limits.check(result)
        result.pop('shader_sha256')
        controls[name] = dict(silhouette=silhouette.measure(runner,tree,inputs),limits=result,
                              footprints=stable.footprint_tests(runner))
        require(controls[name]['silhouette'].pop('shader_sha256')==gpu.shader_digest(),'Tree changed')
    require(controls['baseline']==controls['candidate'],'Changed an existing reconstruction control')
    return controls['candidate']


def cove(runner,trees,dest):
    """Mute only opaque window RGB. Keep depth, the visible house and coverage."""
    import render_water_inlet as inlet
    cxx = shutil.which('g++')
    require(cxx,'FFT replay needs g++')
    bind(trees['candidate'])
    frames,times,driver = inlet.native_frames(runner,cxx,(16.,17.,20.,24.))
    sc = inlet.make_scene(2.,shelf=False)
    shadow = inlet.shadows(sc['eye'],shelf=False)
    outputs = {}
    for name,tree in trees.items():
        bind(tree)
        for label,hdr,display in inlet.snapshots(runner,tree.parent,sc,shadow,frames[1],
                                                times[1],'WATER_INLET',{'lit':{},'dark':{}},
                                                mute={'dark':'window'}):
            path = dest/(name+'-'+label+'.png')
            inlet.bench.png(path,display)
            outputs[name,label] = hdr,display,sha256(path.read_bytes()).hexdigest()
            if name=='baseline' and label=='lit':
                archived = gpu.ROOT/'docs/images/water-bed-motion-cove.png'
                require(path.read_bytes()==archived.read_bytes(),'Original cove image changed')
            print(name,label,outputs[name,label][-1][:16],flush=True)
    def diff(l,r):
        return sum(p!=q for a,b in zip(l,r) for p,q in zip(a,b))
    changes,window = {},{}
    for idx,stage in enumerate(('hdr','display')):
        changes[stage] = {label:diff(outputs['baseline',label][idx],outputs['candidate',label][idx])
                          for label in ('lit','dark')}
        window[stage] = {key:diff(outputs[key,'lit'][idx],outputs[key,'dark'][idx]) for key in trees}
        require(min(window[stage].values())>0,'Missing window reflection')
    return dict(size=[inlet.WIDTH,inlet.HEIGHT],seconds=times[1],pitch=2.,compute=driver['gl'],
                sha256={'-'.join(k):v[-1] for k,v in outputs.items()},land_and_alpha_preserved=True,
                changed_pixels=changes,window_pixels=window)


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--cove',action='store_true',help='Render the cabin and water with/without window light')
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Use a fresh directory outside shaders')
    dest.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-window-edge-') as temp:
            work = Path(temp)
            commit,base = archived_tree(work,REFERENCE)
            trees = dict(baseline=base/'shaders',candidate=current)
            hashes = {k:bind(v) for k,v in trees.items()}
            runner = timer(work,args.cxx)
            runner.draws = []
            result = dict(reference_commit=commit,baseline_sha256=hashes['baseline'],
                          shader_sha256=hashes['candidate'],scope=__doc__)
            result['controls'] = regression(runner,trees)
            result['footprints'] = reflection_edge_fixture.run(runner,*trees.values())
            result['rays'] = reflection_edge_rays.traced_sweeps(runner,trees)
            result['gallery'] = reflection_edge_gallery.compare(runner,trees,dest)
            if args.cove:
                result['cove'] = cove(runner,trees,dest)
            require(hashes=={k:bind(v) for k,v in trees.items()},'Input tree changed')
            result.update(ok=True,graphics=runner.gl)
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as out:
        json.dump(result,out,indent=2,allow_nan=False)
        out.write('\n')


if __name__=='__main__':
    main()
