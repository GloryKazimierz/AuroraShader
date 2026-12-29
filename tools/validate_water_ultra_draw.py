"""Draw the shipped Ultra water resolve with its full sampler set and two history frames."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from compile_glsl import ROOT
from render_water_fft_gallery import native_frames
from validate_gpu import Runner, half, require, shader_digest
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_caustics import combined_scene, shadow_scene, shadow_uniforms
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_transport import FORMATS, tile_modes
from validate_settings_profiles import load_profiles
from validate_water_depth import inverse_matrix


ULTRA_SAMPLERS = {
    'colortex0','colortex1','colortex5','colortex6','colortex7','colortex8','colortex9',
    'colortex10','colortex11','colortex13','colortex14','depthtex0','depthtex1',
    'shadowtex0','shadowtex1','shadowcolor0','shadowcolor1',
    'waterFftDisplacementSampler','waterFftPreviousDisplacementSampler','waterFftMomentSampler',
}


def ultra_inputs(runner, scene, options):
    width, height = scene['width'], scene['height']
    source = scene['textures']
    # A nonwater transparent draw overlaps the water on the left edge.
    for row in source['colortex8']:
        row[:8] = [(1., 0., 1., 0.)] * 8
    source['colortex0'] = [[tuple(half(c) for c in pixel) for pixel in row] for row in source['colortex0']]
    fields = prepare_tiles(runner, scene, options)
    pairs = [(name, source[name], FORMATS[name]) for name in ('colortex5','colortex6','depthtex1')]
    inverse_projection = [u for u in scene['uniforms'] if u[0]=='gbufferProjectionInverse']
    fields['colortex10'] = runner.render('Ultra reflection depth bounds', runner.pair('deferred1',options),
        width//8, height//8, pairs, inverse_projection, storage='R32F')
    require(any(p[0]>0 for row in fields['colortex10'] for p in row), 'No matched reflection depth tiles')
    require(any(p[0]<=p[1] and p[2]<=p[3] for row in fields['colortex11'] for p in row), 'No verified refraction tiles')
    formats = dict(FORMATS, colortex0='RGBA16F', colortex10='R32F')
    shadows = shadow_scene(2., .08, -4.)
    # Caustics occupy shadowcolor0. The authored bed has no lake-top records.
    depth = next(data for name,data,_ in shadows if name == 'shadowtex1')
    shadows.append(('shadowcolor1',[[(0.,)*4]*len(row) for row in depth],'R32F'))
    return [(name, data, formats[name]) for name,data in fields.items()] + shadows


def test(runner, cxx):
    options = {name:int(value) if isinstance(value,str) else value
               for name,value in load_profiles(ROOT)['WATER_ULTRA'].items()}
    options.update(IRIS_FEATURE_PER_BUFFER_BLENDING=True, IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True)
    options.setdefault('SKY_STYLE',1)
    require(tile_modes(options)==(True,True) and options['WATER_LAKE_GUARD']==1,
            'Expected Ultra to share bed and sky tiles with lake guard enabled')
    scene = combined_scene()
    fixed = ultra_inputs(runner,scene,options)
    width,height=scene['width'],scene['height']
    frames,times,compute=native_frames(runner,cxx)
    zero=[[(0.,0.,0.,0.)]*width for _ in range(height)]
    history=(zero,zero)
    results=[]
    native=scene['textures']['colortex0']
    uniforms=dict((name,(kind,values)) for name,kind,values in scene['uniforms']+shadow_uniforms())
    uniforms.update(gbufferPreviousProjection=uniforms['gbufferProjection'],
                    gbufferPreviousModelView=('m4',matrix_uniform(inverse_matrix(scene['model']))),
                    previousCameraPositionInt=uniforms['cameraPositionInt'], previousCameraPositionFract=uniforms['cameraPositionFract'],
                    viewWidth=('f1',(width,)),viewHeight=('f1',(height,)),moonPhase=('i1',(0,)))
    active=runner.pair('composite1', options)
    flat=runner.pair('composite1',dict(options,WATER_CAUSTICS_STRENGTH=0.0))
    for counter,index in enumerate((2,3)):
        frame=frames[index]
        fields=fixed+[('colortex13',history[0],'RGBA16F'),('colortex14',history[1],'RG32F'),
                      ('waterFftDisplacementSampler',frame['displacement'],'RG32F'),
                      ('waterFftPreviousDisplacementSampler',frame['previous'],'RG32F'),
                      ('waterFftMomentSampler',frame['moments'],'RGBA32F')]
        samplers=sorted(name for name,_,_ in fields)
        require(samplers==sorted(ULTRA_SAMPLERS),'Unexpected Ultra bindings: '+str(samplers))
        uniforms.update(frameTimeCounter=('f1',(times[index],)),frameTime=('f1',(times[3]-times[2],)),frameCounter=('i1',(counter,)))
        values=[(name,kind,value) for name,(kind,value) in uniforms.items()]
        def draw(program,slot,optional=()):
            return runner.render('Ultra full water draw',program,width,height,fields,values,storage='RGBA16F',
                optional=list(uniforms)+list(optional),extra_targets=((1,1,'RGBA16F'),(2,2,'RG32F')),read_target=slot)
        # One FBO always has all three outputs. Replay identical inputs to read
        # each attachment without changing previous-frame history in between.
        color,state,metadata=(draw(active,slot) for slot in (0,1,2))
        channel_checks=positive=aged=overlay=0
        for y in range(height):
            for x in range(width):
                rgb=color[y][x];foam=state[y][x];meta=metadata[y][x]
                require(all(math.isfinite(c) for c in rgb+foam+meta),'Nonfinite Ultra MRT output')
                require(rgb[3]==native[y][x][3],'Ultra changed native alpha')
                if x<8:
                    require(rgb==native[y][x] and foam==(0.,)*4 and meta[:2]==(0.,0.),'Ultra replaced a transparent overlay')
                    overlay+=1
                if meta[1]==float(counter+1):
                    require(meta[0]==scene['textures']['colortex7'][y][x][3], 'Foam depth metadata differs')
                    require(0.<=foam[0]<=.601 and 0.<=foam[1]<=2.5,'Invalid coverage/age')
                    channel_checks+=1
                    positive+=foam[0]>0.
                    aged+=foam[1]>0.
        require(channel_checks>width*height//2 and positive>20,'No verified spectral foam on the visible water')
        require((counter==0 and aged==0) or (counter==1 and aged>0),'Previous frame was not correctly rejected/reused')
        comparisons=0
        if counter==0:
            unmodulated=draw(flat,0,samplers)
            comparisons=sum(color[y][x][:3]!=unmodulated[y][x][:3] for y in range(8,height-8) for x in range(16,width-8))
            require(comparisons>20,'Caustic control left the confirmed interior unchanged')
        results.append(dict(time=times[index],history_pixels=channel_checks,nonzero_foam=positive,
                            surviving_history_pixels=aged,exact_overlay_pixels=overlay,caustic_control_changed= comparisons if counter==0 else None))
        history=(state,metadata)
    return dict(ok=True,shader_sha256=shader_digest(),gl=runner.gl,compute_gl=compute['gl'],width=width,height=height,
                samplers=samplers,simultaneous_samplers=len(samplers),frames=results,
                attachments=['colortex0 RGBA16F','colortex13 RGBA16F','colortex14 RG32F'],
                scope='Native Ultra composite1, real spectral compute, deferred1 and planar prepass. Authored paired slab/shadow data and foreground overlay; explicit host history feedback. No in-game scheduling or frame-time measurement.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    output=(ROOT/args.report).resolve()
    require(ROOT.resolve() in output.parents and not output.exists(),'Use a fresh report path in the project')
    digest=shader_digest()
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-ultra-draw-') as folder:
        data=test(Runner(Path(folder),args.cxx),args.cxx)
    require(digest==data['shader_sha256'],'Shader changed during test')
    with output.open('x',encoding='utf8') as stream:json.dump(data,stream,indent=2,allow_nan=False)
    print('PASS Ultra draw',data['simultaneous_samplers'],data['frames'])
