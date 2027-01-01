"""Filtered solar glints on recorded water, a moving plane and the inlet.

Use the same archived shader tree for the paired draws in all sections.
The grid and motion tests isolate the highlight. The optional gallery
includes sky, screen reflections, bloom and the pack display transform.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import analytic_sunset as inlet
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import solar_motion
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_glint_edge import OPTIONS, fixture, W, H
from validate_iris_water_patch import archived_tree
import wind_oracle


REFERENCE = 'd5bf78ee1653f9e04addf5d6d65f54f89b8fe6e8'


def controls(runner,trees,*,sun_degrees=25,strength=.6):
    # Reuse captured records across both revisions. The first three rows
    # are invalid layer, cave and stale depth. FFT cases use valid test
    # moments to isolate the resolve from generation of the height field.
    cases = {}
    for name in ('sun','fft','zero','waves-off','detail-off','disabled','rain',
                 'moon','horizon','fft-rain','fft-moon','fft-zero'):
        fft = name.startswith('fft')
        angle = 5 if name=='horizon' else sun_degrees
        textures,u = fixture(angle,angle,fft)
        inputs = dict(OPTIONS,WATER_WAVE_STRENGTH=strength,WATER_FFT=int(fft),IRIS_FEATURE_COMPUTE_SHADERS=fft,
                      IRIS_FEATURE_CUSTOM_IMAGES=fft,WATER_CELESTIAL_GLINT=int(name!='disabled'))
        if name.endswith('zero'):
            inputs['WATER_WAVE_STRENGTH'] = 0.
        if name=='waves-off':
            inputs['WATER_WAVES'] = 0
        if name=='detail-off':
            inputs['WATER_SURFACE_DETAIL'] = 0
        if name.endswith('moon'):
            u['sunPosition'] = ('sunPosition','f3',tuple(-x for x in u['shadowLightPosition'][2]))
        u['rainStrength'] = ('rainStrength','f1',(float(name.endswith('rain')),))
        native = next(img for k,img,_ in textures if k=='colortex0')
        required = {'colortex0'}
        if name!='disabled':
            required.update(('shadowLightPosition','sunPosition','colortex7','colortex8','depthtex0'))
            if fft:
                required.add('waterFftMomentSampler')
        optional = (set(u)|{k for k,_,_ in textures})-required
        frames = {}
        for key,tree in trees.items():
            bind(tree)
            pair = runner.pair('composite1',inputs)
            frame = runner.render(name,pair,W,H,textures,list(u.values()),optional=optional)
            require(inlet.bench.finite_image(frame) and
                    all(a[3]==b[3] for f,s in zip(frame,native) for a,b in zip(f,s)),
                    'Lost alpha or invalid color '+name)
            frames[key] = frame
        old,new = frames['baseline'],frames['candidate']
        require(old[:3]==new[:3],'Invalid receivers changed')
        delta = max(abs(x-y) for f,s in zip(old,new) for a,b in zip(f,s) for x,y in zip(a,b))
        require(delta>.001 if name in ('sun','fft') else delta==0.,'Unexpected change '+name)
        cases[name] = delta
    return cases


def lake(runner,trees,dest):
    scene = inlet.make_scene(4.,shelf=False)
    vertex = inlet.vertex_file(runner)
    results = {}
    for angle in (15,25):
        u = inlet.setup(scene,angle,16.)
        files = {}
        for label,tree in trees.items():
            bind(tree)
            hdr,screen,_ = inlet.render(runner,tree,scene,vertex,u,False)
            path = dest/f'wind-{label}-{angle}.png'
            inlet.bench.png(path,screen)
            files[path.name] = sha256(path.read_bytes()).hexdigest()
            if label=='baseline':
                old,display = hdr,screen
        wet = 0
        for j,(row,other) in enumerate(zip(hdr,old)):
            for i,(a,b) in enumerate(zip(row,other)):
                if a!=b:
                    require(a[3]==b[3] and scene['mask'][j][i][0],'Unexpected dry change')
                    wet += 1
        changed = sum(a!=b for row,other in zip(display,screen) for a,b in zip(row,other))
        def window(frame):
            red = [[v[0] for v in row[277:340]] for row in frame[139:]]
            return dict(clipped=sum(row.count(255) for row in red),
                        vertical=sum(abs(a-b) for row,other in zip(red,red[1:]) for a,b in zip(row,other)))
        before,after = window(display),window(screen)
        require(0<wet<scene['water_pixels'] and changed>0 and after['vertical']>before['vertical'],
                'No additional reflection detail')
        results[str(angle)] = dict(changed_hdr=wet,changed_display=changed,window_xywh=[277,139,63,149],
                                   baseline=before,candidate=after,files=files)
        print(angle,results[str(angle)],flush=True)
    return results


def measure(runner,trees,dest):
    result = dict(oracle=wind_oracle.exercise(runner,trees['candidate']),controls=controls(runner,trees))
    print('Controls',result['controls'],flush=True)
    motion = solar_motion.compare(runner,trees,dest)
    for key in ('15','25'):
        a,b = [motion[build]['angles'][key] for build in ('baseline','candidate')]
        require(b['crest']['mean']>2*a['crest']['mean'] and b['clipped_mean']<a['clipped_mean'],
                'Weak or overexposed crests')
        require(b['shift_peak']<=3 and b['step']['p99']<32 and b['step']['peak']<=48,
                'Glint moved too abruptly')
    result['motion'] = motion
    return result


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--gallery',action='store_true',help='Render paired inlet images instead of isolated tests')
    mode.add_argument('--high-sun',action='store_true',help='Repeat the motion comparison at 35, 55 and 75 degrees')
    args = parser.parse_args()
    current = gpu.SHADERS
    dest = args.output.resolve()
    require(not dest.exists() and current not in dest.parents,'Need new output outside shaders')
    dest.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=dest,prefix='wind-') as tmp:
            work = Path(tmp)
            revision,previous = archived_tree(work,REFERENCE)
            trees = dict(baseline=previous/'shaders',candidate=current)
            hashes = {name:bind(tree) for name,tree in trees.items()}
            require(len(set(hashes.values()))==2,'Need two builds')
            with sequence(work,args.cxx) as runner:
                if args.gallery:
                    result = dict(lake=lake(runner,trees,dest))
                elif args.high_sun:
                    extra = solar_motion.compare(runner,trees,dest,angles=(35,55,75))
                    for key,case in extra['candidate']['angles'].items():
                        require(case['shift_peak']<=3 and case['step']['peak']<=48,
                                'Unstable high sun at '+key)
                    result = dict(motion=extra)
                else:
                    result = measure(runner,trees,dest)
                require(hashes=={name:bind(tree) for name,tree in trees.items()},'Inputs changed')
                result.update(ok=True,scope=__doc__,gl=runner.gl,shader_sha256=hashes,
                              reference_commit=revision)
    finally:
        bind(current)
    with (dest/'report.json').open('x',encoding='utf8',newline='\n') as stream:
        json.dump(result,stream,allow_nan=False,indent=2)
        stream.write('\n')


if __name__=='__main__':
    main()
