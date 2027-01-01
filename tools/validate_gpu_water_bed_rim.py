"""Verify the confidence hand-off between stepped and planar water receivers.

All scenes are synthetic. Timing is for composite1 alone. No game frame time
or in-game appearance is inferred from the standalone driver.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import bed_fixture as bed
from bed_rim_oracle import check_planar_hit
from benchmark_water_current import CaptureTimer
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
import validate_gpu_water_bed_motion as motion
from validate_gpu_water_stepped import prepare_tiles, trace
from validate_iris_water_patch import archived_tree

REFERENCE = 'e2b47a91b62e0f8a58cf2c721b374c85cd038aad'


def probes(runner, trees):
    """Check both screen axes and the transition in the 33-frame sequence."""
    rows = []
    for step in (5.44,5.47,5.49,5.499,5.505,4.06,4.04,4.02,4.):
        scene = bed.terrace_scene(pitch=42.,step=step)
        source = (80,52) if step>5. else (50,36)
        x,y = source
        expected = bed.expected_hit(scene,x,y)
        row = dict(step=step,source=source,endpoint=expected['screen'])
        for axis,sc in [('y',scene),('x',motion.roll_quarter(scene))]:
            bind(trees['candidate'])
            tiles = prepare_tiles(runner,sc,dict(WATER_REFRACTION=4))
            hits = {}
            for label,tree in trees.items():
                bind(tree)
                rays = trace(runner,sc,4,tiles)
                hits[label] = rays[y][x] if axis=='y' else rays[159-x][y]
            old,new = hits['baseline'],hits['candidate']
            require(old[:3]==new[:3] and new[3]<=old[3],'Changed receiver or increased support')
            if step==5.505:
                require(old==new==(-1.,)*4,'Mixed footprint should miss')
            else:
                u,v = expected['pixel']
                target = (u,v) if axis=='y' else (v,159-u)
                require(new[:2]==target and abs(new[2]-expected['length'])<.0005,
                        'Wrong refracted location after roll')
                if expected['supported']:
                    require(old[3]==1. and 0.<new[3]<1.,'Missing planar transition')
                    if axis=='y':
                        row['analytic'] = check_planar_hit(scene,x,y,expected,old,new)
                else:
                    require(old==new and new[3]>0.,'Mixed-tile control changed')
            row[axis] = hits
        require(abs(row['x']['candidate'][3]-row['y']['candidate'][3])<.003,
                'Rim response depends on camera roll')
        rows.append(row)
    for axis in ('x','y'):
        weights = [r[axis]['candidate'][3] for r in rows]
        require(all(a>b for a,b in zip(weights[:3],weights[1:4])),'Joint should fade')
        require(all(0.<b-a<.3 for a,b in zip(weights[5:],weights[6:])),'Abrupt tile transition')
    return rows


def measure_profiles(runner, trees):
    """Measure the same mode before and after the edge correction."""
    from benchmark_water_current import measure
    from render_water_bench import finite_image
    from validate_gpu_water_transport import slab_scene
    from validate_gpu_water_stepped import FORMATS, OPTIONS
    cases = {}
    for name in ('flat','wall','reverse','steep'):
        scene = (slab_scene(320,192,depth=1.8,pitch=42.) if name=='flat' else
                 bed.terrace_scene(320,192,pitch=62. if name=='steep' else 42.,
                                    waves=.07,near_shelf=name=='reverse'))
        bind(trees['candidate'])
        textures = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
        inputs = [(k,v,FORMATS[k]) for k,v in textures.items()]
        optional = list(textures)+[u[0] for u in scene['uniforms']]
        draws = {}
        for label,tree in trees.items():
            bind(tree)
            pair = runner.pair('composite1',dict(OPTIONS,WATER_REFRACTION=4))
            image = runner.render(name,pair,320,192,inputs,scene['uniforms'],
                                  optional=optional,storage='RGBA16F')
            require(finite_image(image),'Invalid HDR')
            draws[label] = (*runner.draws[-1],pair)
            if label=='baseline':
                old = image
        changed = 0
        for row,col in zip(old,image):
            for a,b in zip(row,col):
                require(a[3]==b[3],'Changed alpha')
                changed += int(a!=b)
        if name=='flat':
            require(changed==0,'A uniform slab should have full support')
        timing = measure(runner,draws,'rim-'+name)
        print(name,changed,timing['summary'],flush=True)
        cases[name] = dict(changed_hdr=changed,size=[320,192],timing=timing)
    return cases


def inlet_replay(runner, trees, dest):
    """Check all land pixels and compare the complete production water preset."""
    import render_water_inlet as inlet
    from hashlib import sha256
    cxx = shutil.which('g++')
    require(cxx, 'Inlet FFT input needs g++')
    bind(trees['candidate'])
    frames,times,driver = inlet.native_frames(runner,cxx,(16.,17.,20.,24.))
    scene = inlet.make_scene(2.,shelf=False)
    shadows = inlet.shadows(scene['eye'],shelf=False)
    images = {}
    for name,tree in trees.items():
        bind(tree)
        for label,hdr,display in inlet.snapshots(runner,tree.parent,scene,shadows,frames[1],
                                                 times[1],'WATER_INLET',{name:{}}):
            path = dest/(label+'.png')
            inlet.bench.png(path,display)
            images[label] = sha256(path.read_bytes()).hexdigest()
            if label=='baseline':
                archived = gpu.ROOT/'docs/images/water-bed-motion-cove.png'
                require(path.read_bytes()==archived.read_bytes(),'Old Inlet image changed')
                old_hdr,old_display = hdr,display
    def differences(a,b):
        return sum(p!=q for ra,rb in zip(a,b) for p,q in zip(ra,rb))
    return dict(size=[inlet.WIDTH,inlet.HEIGHT],seconds=times[1],pitch=2.,compute=driver['gl'],
                sha256=images,land_and_alpha_preserved=True,
                changed_hdr=differences(old_hdr,hdr),changed_display=differences(old_display,display))


def patterned_ledge(runner,trees,dest):
    """Follow the same screen samples on the original checker material."""
    from hashlib import sha256
    from render_water_bench import png
    sheet,rows = [],[]
    for i in range(29,33):
        scene = bed.terrace_scene(pitch=42.,step=4.64-.02*i)
        tex = prepare_tiles(runner,scene,dict(WATER_REFRACTION=4))
        pair = motion.resolve_pair(runner,scene,tex,trees)
        image = motion.draw_sheet(runner,pair)
        sheet.extend(image)
        rows.append(dict(frame=i,display_at_probe=[image[59][x] for x in (50,210)],
                         changed_display=sum(line[x]!=line[x+160] for line in image for x in range(160))))
    path = dest/'pattern.png'
    png(path,sheet)
    require(rows[0]['changed_display']==rows[1]['changed_display']==0,'Changed mixed-tile control')
    require(min(row['changed_display'] for row in rows[2:])>0,'Pattern did not exercise rim')
    return dict(frames=rows,sha256=sha256(path.read_bytes()).hexdigest())


def check_trajectory(row):
    """Use fixed camera populations, including the full occlusion control."""
    near = row['near']
    require(row['frames']==33 and row['rays']==253440,'Incomplete trajectory')
    require(row['pairs']==(220918 if near else 223652),'Unexpected sample count')
    require(row['hidden']==(19064 if near else 0),'Wrong occlusion control')
    require(not row['new_hits'] and not row['lost_hits'],'Changed first-hit visibility')
    before,after = row['baseline'],row['candidate']
    for sample in (before,after):
        require(sample['hidden_rejected']==row['hidden'] and not sample['wrong_face'],'Hidden surface')
        require(not sample['mixed_taps'] and not sample['pixel_mismatches'],'Mixed colour or wrong pixel')
        require(sample['max_path_error_m']<.0005,'Incorrect optical distance')
    require(after['weight']>=.995*before['weight'],'Suppressed too much refraction')
    require(after['cross_weight']>=.995*before['cross_weight'],'Suppressed cross-face refraction')
    require(after['jumps_09']*2<=before['jumps_09'] and after['jumps_05']<before['jumps_05'],
            'No improvement at large transitions')
    require(after['energy']<.97*before['energy'] and after['cross_energy']<=before['cross_energy'],
            'Confidence variation too high')
    if not near:
        require(after['hdr_energy']<before['hdr_energy'],'Visible water colour did not improve')


def main(timer=CaptureTimer):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    parser.add_argument('--cove',action='store_true',help='Also render Moonlit Inlet with FFT')
    args = parser.parse_args()
    dest = args.output.resolve()
    current = gpu.SHADERS
    require(not dest.exists() and current not in dest.parents,'Choose a fresh directory outside shaders')
    dest.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-rim-') as temp:
            work = Path(temp)
            commit,base = archived_tree(work,REFERENCE)
            trees = dict(baseline=base/'shaders',candidate=current)
            hashes = {k:bind(v) for k,v in trees.items()}
            runner = timer(work,args.cxx)
            runner.draws = []
            result = dict(reference_commit=commit,reference_sha256=hashes['baseline'],
                          shader_sha256=hashes['candidate'],scope=__doc__)
            result['quarter_turn'] = motion.side_probe(runner)
            result['probes'] = probes(runner,trees)
            result['motion'] = []
            result['track'] = []
            for near in (False,True):
                row = motion.sequence(runner,trees,dest,near,track=None if near else result['track'])
                check_trajectory(row)
                result['motion'].append(row)
            result['pattern'] = patterned_ledge(runner,trees,dest)
            result['timings'] = measure_profiles(runner,trees)
            if args.cove:
                result['cove'] = inlet_replay(runner,trees,dest)
            require(hashes=={k:bind(v) for k,v in trees.items()},'Shader tree changed during validation')
            result.update(graphics=runner.gl,ok=True)
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
