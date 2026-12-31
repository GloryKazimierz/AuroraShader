"""Draw the Aurora Coast preset on captured FFT water. Compare reflected ribbons on/off."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from compile_glsl import ROOT
import render_water_bench as bench
from render_water_fft_gallery import native_frames, read_field
from validate_gpu import Runner, half, require, shader_digest, write_text
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import FORMATS
from validate_settings_profiles import load_profiles
from validate_water_aurora_coast import COAST_SAMPLERS, coast_tiles, final_display
from validate_water_depth import inverse_matrix

WIDTH, HEIGHT, PITCH = 320, 184, 25.


def shadows(eye):
    # Directly overhead moon. Project the same opaque boxes and bed that the camera sees.
    model = ((1,0,0,eye[0]), (0,0,-1,-eye[2]), (0,1,0,eye[1]), (0,0,0,1))
    projection = ((1/32,0,0,0), (0,1/32,0,0), (0,0,-1/32,0), (0,0,0,1))
    size=256
    pixels=[]
    for y in range(size):
        z=32.-64.*(y+.5)/size
        row=[]
        for x in range(size):
            u=64.*(x+.5)/size-32.
            top=max([high[1] for low,high,_,_ in bench.BOXES if low[0]<=u<=high[0] and low[2]<=z<=high[2]]+[-2.])
            row.append((.5-top/64.,0.,0.,1.))
        pixels.append(row)
    return ('shadowtex1',pixels,'R32F'), [('shadowModelView','m4',matrix_uniform(model)),
                                          ('shadowProjection','m4',matrix_uniform(projection)),
                                          ('shadowModelViewInverse','m4',matrix_uniform(inverse_matrix(model))),
                                          ('shadowProjectionInverse','m4',matrix_uniform(inverse_matrix(projection)))]


def capture(runner, scene, options, common, frame, bound, vertex):
    height,width = len(scene['mask']),len(scene['mask'][0])
    mask=scene['mask']
    atlas=[[ (.13,.23,.28,.55 if cell[0] else 0.) for cell in row] for row in mask]
    textures=[('gtexture',atlas,'RGBA32F'),('lightmap',[[(.63,.69,.82,1.)]],'RGBA32F'),
              ('depthtex2',scene['depth'],'R32F'),('colortex15',[[(0.,)*4]*16 for _ in range(2)],'RGBA32F'),
              ('waterFftOutputSampler',frame['field'],'RGBA32F'),*bound]
    _,fragment=runner.pair('gbuffers_water',options)
    native=runner.render('Aurora Coast water capture',(vertex,fragment),width,height,textures,common,
                         optional=[k for k,_,_ in common],storage='RGBA16F',
                         extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),capture_all=True)
    record,owner=[read_field(Path(str(runner.last_output)+'.slot'+str(i)),width,height) for i in (1,2)]
    # A valid zero-gradient FFT field, with all other capture inputs unchanged.
    # This catches silent fallback to the independent six-wave approximation.
    zero_spectral=[[(0.,0.,0.,1.)]*len(row) for row in frame['field']]
    calm_textures=[(k,zero_spectral if k=='waterFftOutputSampler' else v,fmt) for k,v,fmt in textures]
    calm=runner.render('zero FFT slope control',(vertex,fragment),width,height,calm_textures,common,
                       optional=[k for k,_,_ in common],extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),read_target=1)
    sky=runner.render('Aurora Coast sky',runner.pair('gbuffers_skybasic',options),width,height,[],common,
                      optional=[k for k,_,_ in common],extra_targets=((1,1,'RGBA8'),),storage='RGBA16F')
    base=[]; front=[]; flat=[]
    up=dict((k,v) for k,_,v in common)['upPosition']
    for y in range(height):
        colors=[];depth=[];flat_row=[]
        for x in range(width):
            opaque=scene['color'][y][x]
            if mask[y][x][0]:
                require(owner[y][x][0]>0 and record[y][x][3]>=0,'Missing captured wave')
                sample=native[y][x]
                colors.append(tuple(half(sample[k]*sample[3]+opaque[k]*(1.-sample[3])) for k in range(3))+(1.,))
                depth.append((record[y][x][3],0.,0.,1.))
                require(calm[y][x][3]==record[y][x][3] and
                        max(abs(a-b) for a,b in zip(calm[y][x][:3],up))<3e-5,'Zero spectral slope failed to flatten this plane')
                flat_row.append(calm[y][x])
            else:
                require(native[y][x][3]==-13,'Water drew over dry land')
                record[y][x]=owner[y][x]=(0.,)*4
                colors.append(opaque if opaque[3]==1. else sky[y][x]);depth.append(scene['depth'][y][x])
                flat_row.append((0.,)*4)
        base.append(colors);front.append(depth);flat.append(flat_row)
    return base,front,record,owner,flat


def prepare_coast(runner,scene,options,shadow,shadow_u,pitch_degrees):
    height,width = len(scene['mask']),len(scene['mask'][0])
    common={k:(typ,v) for k,typ,v in scene['uniforms']}
    moon=common['sunPosition'][1]
    pitch=math.radians(pitch_degrees);s,c=math.sin(pitch),math.cos(pitch)
    rotation=((1,0,0,0),(0,c,-s,0),(0,s,c,0),(0,0,0,1))
    common.update(gbufferModelView=('m4',matrix_uniform(rotation)),sunPosition=('f3',tuple(-q for q in moon)),
                  moonPosition=('f3',moon),shadowLightPosition=('f3',moon),moonPhase=('i1',(0,)),
                  fogColor=('f3',(.055,.065,.11)),skyColor=('f3',(.022,.028,.065)),renderStage=('i1',(4,)),
                  auroraWaterBiomeWeights=('f3',(0.,0.,1.)),biome_precipitation=('i1',(1,)))
    common.update({k:(typ,v) for k,typ,v in shadow_u})
    bound=[('colortex5',scene['color'],'RGBA16F'),('colortex6',scene['depth'],'R32F'),('depthtex1',scene['depth'],'R32F')]
    bounds=runner.render('Reflection bounds',runner.pair('deferred1',options),width//8,height//8,bound,
                         [('gbufferProjectionInverse',*common['gbufferProjectionInverse'])],storage='R32F')
    bound.append(('colortex10',bounds,'R32F'))
    # The overhead fixture has opaque geometry only, no marked waterfall contacts.
    blank=[[(0.,)*4]*len(row) for row in shadow[1]]
    bound.extend([shadow,('shadowtex0',shadow[1],'R32F'),('shadowcolor0',blank,'R32F')])
    vertex=runner.scratch/f'water-plane-{runner.sequence}.vert'
    declarations='out vec2 lmcoord,texcoord;out vec4 glcolor;out vec3 normalView;flat out int waterSurface;out float waterInterfaceHeight;out vec2 waterImpactEvidence;'
    assignments='texcoord=gl_MultiTexCoord0.xy;lmcoord=vec2(.5/16.,15.5/16.);glcolor=vec4(1);normalView=benchNormal;waterSurface=1;waterInterfaceHeight=.875;waterImpactEvidence=vec2(0.0);'
    write_text(vertex,bench.WATER_VERTEX.replace('void main() {',declarations+'\nvoid main() {'+assignments))
    return common,bound,vertex


def compare(runner,cxx):
    profile=load_profiles(ROOT)['WATER_AURORA']
    require(all(profile[n]=='1' for n in ('WATER_FFT','WATER_BIOLUMINESCENCE','WATER_FOAM','WATER_SCREEN_REFLECTIONS','WATER_AURORA_REFLECTION')), 'Wrong preset')
    options=dict(profile,IRIS_FEATURE_PER_BUFFER_BLENDING=True,IRIS_FEATURE_COMPUTE_SHADERS=True,IRIS_FEATURE_CUSTOM_IMAGES=True)
    options.setdefault('SKY_STYLE',1)
    frames,times,driver=native_frames(runner,cxx,(16.,17.,24.))
    bench.SUN=(0.,1.,0.)
    scene=bench.make_scene(PITCH,WIDTH,HEIGHT)
    # Authored opaque moonlit surfaces. Empty depth stays empty in the pre-translucent snapshot.
    scene['color']=[[tuple(half(c*scale) for c,scale in zip(p[:3],(.12,.15,.22)))+(p[3],) for p in row] for row in scene['color']]
    shadow,shadow_u=shadows(scene['eye'])
    common,bound,vertex = prepare_coast(runner,scene,options,shadow,shadow_u,PITCH)
    results=[]; effects=[]; normals=[]; sheet=[]
    water=[(x,y) for y,row in enumerate(scene['mask']) for x,p in enumerate(row) if p[0]]
    land=[(x,y) for y,row in enumerate(scene['mask']) for x,p in enumerate(row) if not p[0]]
    for i in (1,2):
        frame=frames[i];seconds=times[i];common['frameTimeCounter']=('f1',(seconds,))
        bindings=[(k,typ,v) for k,(typ,v) in common.items()]
        base,front,record,owner,flat=capture(runner,scene,options,bindings,frame,bound,vertex)
        normals.append([record[y][x][:3] for x,y in water])
        fields=[*bound,('colortex0',base,'RGBA16F'),('depthtex0',front,'R32F'),('colortex8',owner,'RGBA8'),
                ('colortex9',[[(.25,0.,0.,1.)]*WIDTH for _ in range(HEIGHT)],FORMATS['colortex9']),
                ('waterFftMomentSampler',frame['moments'],'RGBA32F'),('waterFftPreviousDisplacementSampler',frame['previous'],'RG32F'),
                ('waterFftDisplacementSampler',frame['displacement'],'RG32F')]
        # Both normal controls share the same empty air-side intervals.
        fields.append(coast_tiles(runner,options,[*fields,('colortex7',record,'RGBA32F')],bindings))
        samplers=sorted([name for name,_,_ in fields]+['colortex7'])
        require(samplers==sorted(COAST_SAMPLERS),'Unexpected ribbon coast bindings: '+str(samplers))
        def draw(surface,overrides=None):
            cfg=dict(options);cfg.update(overrides or {})
            tex=[*fields,('colortex7',surface,'RGBA32F')]
            optional=[k for k,_,_ in bindings]
            if 'WATER_DIAGNOSTIC' in cfg:optional.extend(k for k,_,_ in tex)
            return runner.render('Profile composite',runner.pair('composite1',cfg),WIDTH,HEIGHT,tex,bindings,
                                 optional=optional,storage='RGBA16F')
        off=draw(record,{'WATER_AURORA_REFLECTION':0});on=draw(record)
        flat_off=draw(flat,{'WATER_AURORA_REFLECTION':0});flat_on=draw(flat)
        ssr=draw(record,{'WATER_DIAGNOSTIC':2})
        delta=lambda left,right,x,y:tuple(right[y][x][k]-left[y][x][k] for k in range(3))
        full=[delta(off,on,x,y) for x,y in water]; effects.append(full)
        changed=sum(any(p) for p in full)
        affected_by_normals=sum(max(abs(a-b) for a,b in zip(p,delta(flat_off,flat_on,x,y)))>.00005 for (x,y),p in zip(water,full))
        hit=sum(p[0]==p[1]==p[2] and p[0]>0 for x,y in water for p in [ssr[y][x]])
        require(changed>200 and affected_by_normals>200 and hit>0,'Expected ribbons, FFT-normal distortion and actual SSR hits')
        require(all(on[y][x]==off[y][x]==base[y][x] for x,y in land),'Nonwater changed in the optical resolve')
        require(all(a[3]==b[3]==p[3] for ar,br,pr in zip(on,off,base) for a,b,p in zip(ar,br,pr)),'Native alpha changed')
        previews=[final_display(runner,options,image) for image in (off,on)]
        magnified=[[tuple(min(255,6*abs(c-d)) for c,d in zip(p,q)) for p,q in zip(a,b)] for a,b in zip(*previews)]
        header=[[(17,21,29)]*(3*WIDTH) for _ in range(18)]
        for j,t in enumerate(('OFF','AURORA COAST','DISPLAY DIFFERENCE X6')):
            bench.draw_text(header,j*WIDTH+4,5,f'{int(seconds)} S / '+t)
        sheet+=header+[a+b+c for a,b,c in zip(previews[0],previews[1],magnified)]
        results.append(dict(seconds=seconds,water_changed=changed,display_changed=sum(p!=q for a,b in zip(*previews) for p,q in zip(a,b)),
                            isolated_ribbon_changed_by_captured_normals=affected_by_normals,confirmed_ssr_pixels=hit))
        print('Coast frame',results[-1],flush=True)
    moving=sum(max(abs(a-b) for a,b in zip(p,q))>.00005 for p,q in zip(*effects))
    varying=sum(a!=b for a,b in zip(*normals))
    require(moving>200 and varying>200,'Captured water or isolated reflection remained static')
    return sheet,dict(ok=True,cases=results,width=WIDTH,height=HEIGHT,water_pixels=len(water),exact_nonwater_pixels=len(land),
        samplers=samplers,simultaneous_samplers=len(samplers),
        changed_normals_between_times=varying,changed_isolated_ribbon_between_times=moving,graphics=runner.gl,compute=driver['gl'],
        profile=profile,scope='Real 2-band FFT, a plane-vertex fixture with the production water fragment, real sky, tiled SSR, composite, bloom and final. Authored moonlit geometry and matching overhead opaque shadow map; no contacts or rain. The time-matched flat-normal control isolates the effect of captured wave normals. Two independent snapshots, no in-game observation or timing.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    output,plate=((ROOT/path).resolve() for path in (args.report,args.plate))
    require(all(ROOT in p.parents and not p.exists() for p in (output,plate)),'Use new evidence paths')
    before=shader_digest()
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix='aurora-ribbon-coast-') as tmp:
        sheet,report=compare(Runner(Path(tmp),args.cxx),args.cxx)
    require(before==shader_digest(),'Shader changed during draw')
    report['shader_sha256']=before
    bench.png(plate,sheet)
    with output.open('x',encoding='utf8') as stream:json.dump(report,stream,indent=2,allow_nan=False)
