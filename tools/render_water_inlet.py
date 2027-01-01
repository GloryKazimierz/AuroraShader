"""Compare Aurora Coast and Moonlit Inlet over a synthetic moonlit cove.

The cabin, terrain, transparent coverage and opaque light depth are authored.
GPU passes supply the sky, two FFT bands, water optics, bloom and final pixels.
This is a controlled view, not a Minecraft screenshot or FPS test.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_fft_gallery import native_frames
from render_water_ribbon_coast import capture, prepare_coast
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_transport import FORMATS
from validate_settings_profiles import load_profiles
from validate_water_aurora_coast import COAST_SAMPLERS, final_display
from water_inlet_scene import WIDTH, HEIGHT, make_scene, shadows


def snapshots(runner,tree,scene,shadow,frame,seconds,name,variants,*,mute=None,draws=None):
    profile = load_profiles(tree)[name]
    options = dict(profile,IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_COMPUTE_SHADERS=True,
                   IRIS_FEATURE_CUSTOM_IMAGES=True)
    options.setdefault('SKY_STYLE',1)
    common,bound,vertex = prepare_coast(runner,scene,options,*shadow,scene['pitch'])
    common['frameTimeCounter'] = ('f1',(seconds,))
    bindings = [(k,typ,v) for k,(typ,v) in common.items()]
    base,front,record,owner,_ = capture(runner,scene,options,bindings,frame,bound,vertex)
    fields = [*bound,('colortex0',base,'RGBA16F'),('depthtex0',front,'R32F'),('colortex8',owner,'RGBA8'),
              ('colortex9',[[(.25,0.,0.,1.)]*WIDTH for _ in range(HEIGHT)],FORMATS['colortex9']),
              ('waterFftMomentSampler',frame['moments'],'RGBA32F'),
              ('waterFftPreviousDisplacementSampler',frame['previous'],'RG32F'),
              ('waterFftDisplacementSampler',frame['displacement'],'RG32F'),
              ('colortex7',record,'RGBA32F')]
    inputs = {k:v for k,v,_ in fields}
    inputs.update(colortex1=scene['normals'])
    tiles = prepare_tiles(runner,dict(width=WIDTH,height=HEIGHT,uniforms=bindings,textures=inputs),options)
    fields.append(('colortex11',tiles['colortex11'],FORMATS['colortex11']))
    require({n for n,_,_ in fields}==COAST_SAMPLERS and len(fields)==16,'Unexpected sampler set')
    for label,change in variants.items():
        # The off control only drops refraction, keeping the same camera,
        # surface normals and GPU depth bounds as the enabled pass.
        cfg = dict(options,**change)
        active = mute_sources(scene,fields,mute[label]) if mute and label in mute else fields
        hdr = runner.render('Cove',runner.pair('composite1',cfg),WIDTH,HEIGHT,active,bindings,
                            optional=[k for k,_,_ in bindings],storage='RGBA16F')
        if draws is not None:
            # Preserve the unmodified composite1 input manifest for paired timing.
            draws[label]=(*runner.draws[-1],runner.sources)
        require(bench.finite_image(hdr),'Invalid HDR output')
        for m,a,b in zip(scene['mask'],base,hdr):
            require(all(p[3]==q[3] and (k[0] or p==q) for k,p,q in zip(m,a,b)),'Changed land or alpha')
        yield label,hdr,final_display(runner,cfg,hdr)


def mute_sources(scene, fields, source):
    # The land itself remains lit. Mute only its contribution in the opaque
    # color snapshot read by the reflected ray. Preserve alpha and every depth.
    colors = dict((k,v) for k,v,_ in fields)['colortex5']
    muted = [list(row) for row in colors]
    pixels = scene['sources'][source]
    require(len(pixels)==scene['visible'][source]>0,'Missing or incomplete light source')
    for x,y in pixels:
        require(not scene['mask'][y][x][0],'Light source behind water')
        muted[y][x] = (0.,0.,0.,colors[y][x][3])
    return [(k,muted if k=='colortex5' else v,fmt) for k,v,fmt in fields]


def lighting(runner,tree,frames,times,driver,dest):
    scene = make_scene(shelf=False)
    shadow = shadows(scene['eye'],shelf=False)
    variants = {'rocks':{},'no-window':{},'no-lamp':{},'steps64':dict(WATER_REFLECTION_STEPS=64)}
    result = {}
    changes = {}
    for label,hdr,display in snapshots(runner,tree,scene,shadow,frames[1],times[1],
                                       'WATER_INLET',variants,mute={'no-window':'window','no-lamp':'lamp'}):
        if label=='rocks':
            reference = hdr
            picture = display
        else:
            changes[label] = dict(linear=count(reference,hdr),display=count(picture,display))
            print(label,changes[label],flush=True)
        target = dest/(label+'.png')
        bench.png(target,display)
        result[label] = sha256(target.read_bytes()).hexdigest()
    for key,difference in changes.items():
        require(difference['linear']>0 and difference['display']>0,'Missing visible difference for '+key)
    return dict(scope='Only the light source in colortex5 is muted. Visible cabin, lamp, water and depths stay fixed. '
                      'The step control restores both sources and changes only the base reflection budget.',
                scene=scene['visible'],graphics=runner.gl,compute=driver['gl'],seconds=times[1],
                dimensions=[WIDTH,HEIGHT],changes=changes,sha256=result)


def angles(runner,tree,frames,times,driver,dest):
    # Rotate in place. Recompute scene depth, camera matrices, visibility
    # and water coverage for each pitch. Keep the bed and FFT frame fixed.
    views = {}
    images = {}
    for pitch in (0.,12.):
        scene = make_scene(pitch,shelf=False)
        shadow = shadows(scene['eye'],shelf=False)
        name = 'level' if pitch==0. else 'down'
        variants = {name:{},name+'-muted':{}}
        for label,hdr,display in snapshots(runner,tree,scene,shadow,frames[1],times[1],
                                           'WATER_INLET',variants,mute={name+'-muted':'window'}):
            if label==name:
                reference = hdr
                picture = display
            else:
                views[name] = dict(pitch=pitch,scene=scene['visible'],linear=count(reference,hdr),
                                   display=count(picture,display))
                print(name,views[name],flush=True)
            target = dest/(label+'.png')
            bench.png(target,display)
            images[label] = sha256(target.read_bytes()).hexdigest()
    require(all(v['linear']>0 and v['display']>0 for v in views.values()),'Window reflection missing at one pitch')
    require(views['down']['scene']['water']>views['level']['scene']['water'],'Unexpected coverage')
    return dict(scope='Rocky inlet at fixed time and eye position. Each control removes the window radiance '
                      'from the opaque reflection source, with geometry, depth and displayed windows preserved.',
                views=views,graphics=runner.gl,compute=driver['gl'],seconds=times[1],
                dimensions=[WIDTH,HEIGHT],sha256=images)


def bed_views(runner,tree,frames,times,driver,dest):
    """Isolate the bed solver at three pitches without changing reflection or waves."""
    views = {}
    images = {}
    for pitch,name in ((2.,'rocks'),(12.,'down'),(0.,'level')):
        scene = make_scene(pitch,shelf=False)
        shadow = shadows(scene['eye'],shelf=False)
        variants = {name:{},name+'-planar':dict(WATER_REFRACTION=1)}
        for label,hdr,display in snapshots(runner,tree,scene,shadow,frames[1],times[1],
                                           'WATER_INLET',variants):
            if label==name:
                reference = hdr
                picture = display
            else:
                views[name] = dict(pitch=pitch,scene=scene['visible'],linear=count(reference,hdr),
                                   display=count(picture,display))
                print(name,views[name],flush=True)
            target = dest/(label+'.png')
            bench.png(target,display)
            images[label] = sha256(target.read_bytes()).hexdigest()
    require(all(v['linear']>0 and v['display']>0 for v in views.values()),'Missing bed refraction')
    return dict(scope='Same Inlet camera, FFT field, SSR, tile pass and post-processing per pair. '
                      'Only the water resolve changes between modes 1 and 4. Mixed tags are invalid for mode 1.',
                views=views,graphics=runner.gl,compute=driver['gl'],seconds=times[1],
                dimensions=[WIDTH,HEIGHT],sha256=images)


def count(a,b):
    return sum(p!=q for row,col in zip(a,b) for p,q in zip(row,col))


def run(runner,tree,frames,times,driver,dest):
    require(times[1]==17. and times[-1]==24.,'Unexpected wave times')
    result = {}
    cases = {}
    for shelf in (False,True):
        scene = make_scene(shelf=shelf)
        shadow = shadows(scene['eye'],shelf=shelf)
        prefix = 'inlet' if shelf else 'rocks'
        cases[prefix] = dict(scene=scene['visible'])
        profile = 'WATER_INLET'
        variants = {prefix:{},prefix+'-straight':dict(WATER_REFRACTION=0)}
        variants[prefix+'-planar'] = dict(WATER_REFRACTION=1)
        variants[prefix+'-march'] = dict(WATER_REFRACTION=2)
        if shelf:
            variants[prefix+'-no-ribbons'] = dict(WATER_AURORA_REFLECTION=0)
        for label,hdr,display in snapshots(runner,tree,scene,shadow,frames[1],times[1],profile,variants):
            print(label,flush=True)
            if label==prefix:
                reference = hdr
                picture = display
            else:
                cases[prefix][label] = dict(linear=count(reference,hdr),display=count(picture,display))
            target = dest/(label+'.png')
            bench.png(target,display)
            result[label] = sha256(target.read_bytes()).hexdigest()
        print(cases[prefix],flush=True)
        if shelf:
            for name,index,label in [('WATER_AURORA',1,'coast'),(profile,-1,'later')]:
                for _,hdr,display in snapshots(runner,tree,scene,shadow,frames[index],times[index],name,{label:{}}):
                    cases[prefix][label] = dict(linear=count(reference,hdr),display=count(picture,display))
                    target = dest/(label+'.png')
                    bench.png(target,display)
                    result[label] = sha256(target.read_bytes()).hexdigest()
                    print(label,cases[prefix][label],flush=True)
    inlet=cases['inlet']
    require(inlet['inlet-straight']['display']>0,'No refraction on the flat shelf')
    require(inlet['inlet-no-ribbons']['display']>0,'No reflected aurora')
    require(inlet['coast']['linear']>0 and inlet['later']['linear']>0,'Missing preset or motion difference')
    require(result['rocks-straight']==result['rocks-planar'],'Flat proof unexpectedly accepted the broken bed')
    require(cases['rocks']['rocks-planar']['display']>0,'Missing stepped-bed contribution')
    require(cases['rocks']['rocks-march']['linear']>0,'Missing stepped-bed refraction control')
    return dict(scope=__doc__,scene=cases,graphics=runner.gl,compute=driver['gl'],seconds=times,
                dimensions=[WIDTH,HEIGHT],sha256=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--beds',action='store_true',help='Compare stepped and planar refraction at three pitches')
    mode.add_argument('--angles',action='store_true',help='Compare level and downward views of the rocky inlet')
    mode.add_argument('--lights',action='store_true',help='Isolate window reflections, lamp and step count')
    args=parser.parse_args()
    dest=args.output.resolve()
    require(gpu.SHADERS not in dest.parents and not dest.exists(),'Choose a new directory outside shaders')
    dest.mkdir()
    original=gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-cove-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            frames,times,driver=native_frames(runner,args.cxx,(16.,17.,20.,24.))
            test = angles if args.angles else lighting if args.lights else run
            if args.beds:
                test = bed_views
            result=test(runner,gpu.SHADERS.parent,frames,times,driver,dest)
    require(original==gpu.shader_digest(),'Shader change')
    result.update(ok=True,shader_sha256=original)
    with (dest/'view.json').open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
