"""One-row FFT lake pan and time control on a native OpenGL driver.

Each 256 by 96 window is an off-axis crop of a level 1920 by 1080 camera.
The scene is a planar water mesh over a uniform authored background. The
production FFT compute stages, gbuffers_water vertex/fragment pair and
composite1 run unmodified. The sampler and depth handoff is explicit, with one
source-alpha layer on the CPU. No Iris runtime, game capture or FPS claim.
"""
import argparse
import json
from dataclasses import dataclass
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as cg
import validate_gpu as gpu
import render_water_fft_gallery as gallery
import render_water_bench as bench
from validate_gpu import require
from validate_gpu_water_transport import FORMATS

W,H=256,96
FULL_W,FULL_H=1920,1080
SUN_DEG=4.
TIMES=(17.,17.25)


@dataclass(frozen=True)
class Camera:
    eye: float
    fov: float
    near: float
    bottom: int
    far: float = 512.

    @property
    def focal(self):
        return .5*FULL_H/math.tan(math.radians(.5*self.fov))


LOW=Camera(1.62,60.,.1,436)
HIGH=Camera(64.,70.,.05,200)

I=[[float(i==j) for i in range(4)] for j in range(4)]
OPTIONS=dict(gallery.OPTIONS,WATER_FFT=1,WATER_WAVES=1,WATER_SURFACE_DETAIL=1,
             WATER_STYLE=1,WATER_FOAM=0,WATER_SCREEN_REFLECTIONS=0,WATER_REFLECTED_CLOUDS=0,
             WATER_REFLECTION_STRENGTH=0.,WATER_IMPACT_RIPPLES=0,SKY_STYLE=1)


def bind(directory):
    gallery.SHADERS=cg.SHADERS=gpu.SHADERS=directory.resolve()
    cg.expand.cache_clear()
    return gpu.shader_digest()


def compute_sources():
    return [cg.configure(cg.expand(cg.SHADERS/(name+'.csh')),gallery.FFT_OPTIONS)
            for name in ('setup','begin','begin1','begin2')]


def projection(shift,camera):
    p=[list(row) for row in bench.perspective_matrix(camera.fov,FULL_W/FULL_H,camera.near,camera.far)]
    p[0][0]*=FULL_W/W
    p[1][1]*=FULL_H/H
    p[1][2]=(2.*(camera.bottom+shift)+H-FULL_H)/H
    return [[bench.f32(v) for v in row] for row in p]


def uniforms(shift,seconds,camera):
    p=projection(shift,camera)
    angle=math.radians(SUN_DEG)
    sun=(0.,100.*math.sin(angle),-100.*math.cos(angle))
    return [('gbufferProjection','m4',bench.matrix_uniform(p)),
            ('gbufferProjectionInverse','m4',bench.matrix_uniform(bench.inverse_matrix(p))),
            ('gbufferModelView','m4',bench.matrix_uniform(I)),
            ('gbufferModelViewInverse','m4',bench.matrix_uniform(I)),
            ('upPosition','f3',(0.,100.,0.)),('sunPosition','f3',sun),('shadowLightPosition','f3',sun),
            ('moonPosition','f3',tuple(-v for v in sun)),('moonPhase','i1',(0,)),
            ('viewWidth','f1',(W,)),('viewHeight','f1',(H,)),('cameraPositionInt','i3',(43,64+math.floor(camera.eye),11)),
            ('cameraPositionFract','f3',(.125,camera.eye%1.,.375)),('frameTimeCounter','f1',(seconds,)),
            ('isEyeInWater','i1',(0,)),('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),
            ('eyeBrightnessSmooth','i2',(240,240)),('fogColor','f3',(.17,.30,.38)),
            ('blindness','f1',(0.,)),('darknessFactor','f1',(0.,)),('rainStrength','f1',(0.,)),
            ('blendFunc','i4',(770,771,1,771))]


def water_mesh(path,shift,camera):
    lines=[key+' '+' '.join(map(str,bench.matrix_uniform(m)))
           for key,m in (('projection',projection(shift,camera)),('modelview',I))]
    corners=((-60.,-8.),(60.,-8.),(60.,-320.),(-60.,-320.))
    for i in (0,1,2,0,2,3):
        x,z=corners[i]
        fields=(x,-camera.eye,z,0.,1.,0.,.5,.5,.5/16.,15.5/16.,10001.,1.,0.,0.,0.,0.)
        lines.append('vertex '+' '.join(map(str,fields)))
    path.write_text('\n'.join(lines)+'\n',encoding='ascii')
    return path


def constant(p):
    return [[p]*W for _ in range(H)]


def capture(r,name,shift,seconds,field,camera):
    water=water_mesh(r.scratch/(name+'.mesh'),shift,camera)
    u=uniforms(shift,seconds,camera)
    bg=constant((.035,.09,.135,1.))
    far=constant((1.,0.,0.,1.))
    tex=[('gtexture',[[(.18,.32,.38,.55)]],'RGBA32F'),('lightmap',[[(1.,1.,1.,1.)]],'RGBA32F'),
         ('colortex5',bg,'RGBA16F'),('colortex6',far,'R32F'),('depthtex1',far,'R32F'),('depthtex2',far,'R32F'),
         ('waterFftOutputSampler',field['field'],'RGBA32F')]
    optional=[n for n,_,_ in tex+u if n!='waterFftOutputSampler']
    native=r.render(name+' water',r.pair('gbuffers_water',OPTIONS),W,H,tex,u,
                    terrain_mesh=water,extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),
                    optional=optional,capture_all=True)
    source=r.last_output
    record,owner=[gallery.read_field(Path(str(source)+'.slot'+str(i)),W,H) for i in (1,2)]
    require(all(round(p[0]*255.)==1 and p[2]>.99 and p[3]==0. for row in owner for p in row),
            'Test plane lost single-layer sky-lit water ownership')
    require(all(.9<sum(q*q for q in p[:3])<1.1 and .5<p[3]<1. for row in record for p in row),
            'Invalid water normals or window depth')
    # The only translucent layer is water. Feed its captured surface depth
    # back as depthtex0 so no independent texture quantization obscures the test.
    color=[[tuple(gpu.half(p[k]*p[3]+bg[0][0][k]*(1.-p[3])) for k in range(3))+(1.,)
            for p in row] for row in native]
    depth=[[(p[3],0.,0.,1.) for p in row] for row in record]
    inputs={'colortex0':color,'colortex5':bg,'colortex6':far,'colortex7':record,'colortex8':owner,
            'colortex9':constant((.25,0.,0.,1.)),'depthtex0':depth,'depthtex1':far}
    tex=[(n,image,FORMATS[n]) for n,image in inputs.items()]
    tex.append(('waterFftMomentSampler',field['moments'],'RGBA32F'))
    optional=[n for n,_,_ in tex+u if n!='waterFftMomentSampler']
    scene=r.render(name+' scene',r.pair('composite1',OPTIONS),W,H,tex,u,optional=optional)
    require(bench.finite_image(scene) and all(p[3]==1. for row in scene for p in row),
            'Nonfinite scene or lost alpha')
    print('Rendered',name,'shift',shift,'t',seconds,flush=True)
    return dict(surface=record,scene=scene,shift=shift,seconds=seconds)


def paired_fields(runner, compiler, baseline, candidate):
    # The old and new graphs may use different layouts. Always run the
    # candidate in the caller's scratch directory for subsequent readback.
    from copy import copy
    bind(baseline)
    original = compute_sources()
    bind(candidate)
    same = original == compute_sources()
    frames, times, driver = gallery.native_frames(runner, compiler, times=TIMES)
    require(frames[0]['field'] != frames[1]['field'], 'Animated FFT field stopped')
    if same:
        return dict(baseline=frames, candidate=frames), times, driver, driver
    previous = copy(runner)
    previous.scratch = runner.scratch/'prior-graph'
    previous.scratch.mkdir()
    bind(baseline)
    old, stamps, old_driver = gallery.native_frames(previous, compiler, times=TIMES)
    bind(candidate)
    require(times == stamps and driver['gl'] == old_driver['gl'], 'Mismatched clock or device')
    for a, b in zip(old, frames):
        for kind in ('seed', 'displacement', 'previous'):
            require(a[kind] == b[kind], 'Swell changed '+kind)
        for key, width in (('field', 128), ('moments', 2)):
            require(len(a[key]) == len(b[key]) and
                    all(left[:width] == right[:width] for left, right in zip(a[key], b[key])),
                    'Swell changed an original '+key+' sample')
    return dict(baseline=old, candidate=frames), times, driver, old_driver


def acquire(r,cxx,baseline,candidate,camera):
    old=bind(baseline)
    new=bind(candidate)
    fields,times,compute,prior=paired_fields(r,cxx,baseline,candidate)
    frames={}
    for key,directory,digest in [('baseline',baseline,old),('candidate',candidate,new)]:
        require(bind(directory)==digest,'Shaders changed before capture')
        frames[key]=[capture(r,key+'-'+label,shift,times[index],fields[key][index],camera)
                     for label,shift,index in (('start',0,0),('pan',1,0),('later',0,1))]
        require(gpu.shader_digest()==digest,'Shaders changed during capture')
    # Run all six frames through the same display transform without bloom.
    combined=[sum((frame['scene'][y] for group in frames.values() for frame in group),[])
              for y in range(H)]
    display=r.render('Matched display',r.pair('final',dict(BLOOM_ENABLED=0,SCENE_COLOR_MODE=1)),
                     W*6,H,[('colortex0',combined,'RGBA32F')])
    require(bench.finite_image(display),'Invalid final output')
    for i,frame in enumerate(frame for group in frames.values() for frame in group):
        frame['display']=[row[i*W:i*W+W] for row in display]
    info=dict(baseline_sha256=old,shader_sha256=new,driver=r.gl,compute_driver=compute,
              fft_times=times,baseline_compute=prior,
              variance=[[m[0] for m in state['moments'][64]] for state in fields['candidate']])
    return frames,info

# Discard the outer two rows/columns so neighboring samples never see a
# screen border. Row y in the first view matches y-1 after the upward pan.
X=range(2,W-2)
Y=range(3,H-2)


def angular_mrad(a,b):
    da=math.sqrt(sum(v*v for v in a[:3]))
    db=math.sqrt(sum(v*v for v in b[:3]))
    chord=math.sqrt(sum((a[k]/da-b[k]/db)**2 for k in range(3)))
    return 2000.*math.asin(min(1.,.5*chord))


def summarize(values):
    ordered=sorted(values)
    return dict(rms=math.sqrt(sum(v*v for v in ordered)/len(ordered)),
                p95=ordered[math.floor(.95*(len(ordered)-1))],peak=ordered[-1])


def compare(first,second,camera):
    shift=second['shift']-first['shift']
    proj=projection(0,camera)
    def metres(depth):
        return proj[2][3]/(2.*depth-1.+proj[2][2])
    groups={}
    changed_pixels={}
    def code(p):
        return tuple(round(255.*min(1.,max(0.,v))) for v in p[:3])
    for y in Y:
        dy=FULL_H*.5-(camera.bottom+y+.5)
        for x in X:
            a=first['surface'][y][x];b=second['surface'][y-shift][x]
            left=first['scene'][y][x];right=second['scene'][y-shift][x]
            disp=first['display'][y][x];other=second['display'][y-shift][x]
            changed=int(code(disp)!=code(other))
            dz=abs(a[3]-b[3])
            # Around depth 1 these RGBA32F components use one 2^-24 step.
            metrics=(angular_mrad(a,b),math.dist(left[:3],right[:3])/math.sqrt(3.),
                     math.sqrt(sum(((u+v)*.5)**2 for u,v in zip(left[:3],right[:3]))/3.),
                     math.dist(disp[:3],other[:3])*255./math.sqrt(3.),
                     dz*(1<<24),abs(metres(a[3])-metres(b[3])))
            footprint=camera.eye*math.hypot(camera.focal,x+.5-W/2.)/(dy*dy-.25)
            masks=['all','identical_depth' if dz==0. else 'different_depth']
            if .375<=footprint<=.75:masks.append('short_fade')
            if 2.<=footprint<=4.:masks.append('long_fade')
            if footprint>=4.5:masks.append('distant')
            if camera==HIGH and camera.bottom+y==248:masks.append('row_248')
            for mask in masks:
                changed_pixels[mask]=changed_pixels.get(mask,0)+changed
                groups.setdefault(mask,[]).append(metrics)
    report={}
    for label,rows in groups.items():
        angle,color,signal,display,steps,depth=map(summarize,zip(*rows))
        report[label]=dict(pixels=len(rows),normal_mrad=angle,linear_rgb=color,
                           changed_pixels_after_rounding_to_rgb8=changed_pixels[label],
                           linear_rgb_nrmse=color['rms']/max(1.e-12,signal['rms']),
                           display_codes=display,depth_ulp=steps,depth_metres=depth)
    report['all']['different_depth_pixels']=len(groups.get('different_depth',[]))
    report['all']['identical_depth_pixels']=len(groups.get('identical_depth',[]))
    return report


def analyze(frames,info,camera):
    report=dict(info,scope=__doc__,reference_resolution=[FULL_W,FULL_H],window=[W,H],
                crop_bottom_left=[(FULL_W-W)//2,camera.bottom],vertical_fov_deg=camera.fov,
                near_m=camera.near,far_m=camera.far,high_altitude=camera==HIGH,
                eye_m=camera.eye,solar_altitude_deg=SUN_DEG,wave_strength=OPTIONS['WATER_WAVE_STRENGTH'],
                options=OPTIONS,
                registration='Compare (x,y) to (x,y-1) with time held fixed. For motion compare the same viewport after 250 ms.',
                metrics='Angular distance of normalized captured normals. RGB RMS per channel in linear HDR and final 0-255 code units. NRMSE uses the RMS of the mean of the registered pair. Depth is captured window-depth spacing and reconstructed positive view Z.',
                bands='Short fade 0.375-0.75 and long fade 2-4 metres per pixel on the analytic plane. Distant >=4.5 metres per pixel.')
    for name,(start,pan,later) in frames.items():
        report[name]=dict(pan=compare(start,pan,camera),wave_motion=compare(start,later,camera))
    for a,b in zip(frames['baseline'],frames['candidate']):
        require(all(p[3]==q[3] for ar,br in zip(a['surface'],b['surface']) for p,q in zip(ar,br)),
                'The surface depth changed between shader versions')
    report['same_depth_between_builds']=True
    # Keep the numerical inverse as produced. Typical generic inversion
    # leaves tiny residues in structural zeros, even on a regular frustum.
    report['inverse_depth_coefficient']=[bench.f32(bench.inverse_matrix(projection(i,camera))[2][2]) for i in (0,1)]
    # In distant crops even one raw depth step can move the inferred wave
    # phase by centimetres. Compare identical depths for the derivative test
    # and retain the complete unfiltered image statistics alongside it.
    for group in ('baseline','candidate'):
        require('identical_depth' in report[group]['pan'],'No identical depths to compare')
    before=report['baseline']['pan']['identical_depth']
    after=report['candidate']['pan']['identical_depth']
    report['check_group']='identical_depth'
    wave=report['candidate']['wave_motion']['all']
    report['checks']={
        'pan_normals_improved':after['normal_mrad']['rms']<before['normal_mrad']['rms'],
        'pan_scene_improved':after['linear_rgb']['rms']<before['linear_rgb']['rms'],
        'pan_display_improved':after['display_codes']['rms']<before['display_codes']['rms'],
        'time_changes_normals':wave['normal_mrad']['rms']>after['normal_mrad']['rms'],
        'time_changes_display':wave['display_codes']['rms']>after['display_codes']['rms']}
    report['ok']=all(report['checks'].values())
    return report


def plate(frames,report,path):
    # Same absolute error scales for both builds. Display frames themselves
    # are the final pass, with no per-image exposure adjustment.
    w=len(X);h=len(Y);gap=12;left=22
    width=left*2+5*w+gap*4
    bg=(13,23,35)
    board=[[bg]*width for _ in range(418)]
    def label(x,y,text,scale=1):
        tile=[[bg]*(6*len(text)) for _ in range(7)]
        bench.draw_text(tile,0,0,text)
        for i,line in enumerate(tile):
            span=[v for v in line for _ in range(scale)]
            for n in range(scale):
                board[y+i*scale+n][x:x+len(span)]=span
    def heat(t):
        stops=((13,25,41),(28,110,143),(74,212,204),(255,210,108),(255,108,83))
        r=min(1.,max(0.,t))*4.
        k=min(3,int(r))
        return tuple(round(a+(r-k)*(b-a)) for a,b in zip(stops[k],stops[k+1]))
    def pixel(rgb):
        return tuple(round(255.*min(1.,max(0.,v))) for v in rgb[:3])
    label(left,16,'FFT WATER   /   ONE PIXEL PAN',2)
    label(left,42,'NATIVE OPENGL   /   FLAT LAKE   /   1080P PIXEL SPACING   /   EYE %G M   /   FOV %G DEG   /   SUN %G DEG'%
          (report['eye_m'],report['vertical_fov_deg'],SUN_DEG))
    names=['START   /   17 S','PAN   /   REALIGNED','WAVES   /   17.25 S',
           'PAN NORMAL   /   0 TO 5 MRAD','PAN RGB   /   0 TO 16 CODES']
    for j,t in enumerate(names):label(left+j*(w+gap),67,t)
    for i,name in enumerate(('baseline','candidate')):
        a,b,c=frames[name]
        m=report[name]['pan']['all']
        top=105+i*138
        label(left,top-18,name.upper()+'   /   ALL PIXELS   /   NORMAL RMS %.6F MRAD   /   DISPLAY RMS %.6F CODES   /   MATCHED DEPTH %d OF %d'%
              (m['normal_mrad']['rms'],m['display_codes']['rms'],m['identical_depth_pixels'],m['pixels']))
        for row,y in enumerate(reversed(Y)):
            for col,x in enumerate(X):
                p=a['display'][y][x];q=b['display'][y-1][x];t=c['display'][y][x]
                n=angular_mrad(a['surface'][y][x],b['surface'][y-1][x])
                e=math.dist(p[:3],q[:3])*255./math.sqrt(3.)
                for j,rgb in enumerate((pixel(p),pixel(q),pixel(t),heat(n/5.),heat(e/16.))):
                    board[top+row][left+j*(w+gap)+col]=rgb
    for y in range(355,364):
        for x in range(245):board[y][left+x]=heat(x/244.)
    label(left,372,'ZERO                              SCALE LIMIT')
    label(left+276,356,'ERROR COLORS SATURATE AT THE STATED LIMITS. DARKER MEANS LESS CHANGE.')
    label(left,395,'SYNTHETIC WATER GEOMETRY   /   FINAL SHADER RGB   /   FIXED EXPOSURE   /   NO GAME CAPTURE')
    bench.png(path,board)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--plate',type=Path,required=True)
    parser.add_argument('--high-altitude',action='store_true',
                        help='Use 64 m eye height and a 70 degree field of view centered on display row 248')
    parser.add_argument('--cxx',default='g++')
    a=parser.parse_args()
    camera=HIGH if a.high_altitude else LOW
    output=a.report.resolve();image=a.plate.resolve()
    require(not output.exists() and not image.exists() and output!=image,'Use fresh output paths')
    cxx=shutil.which(a.cxx)
    require(cxx,'No C++ compiler found')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='fft-pan-') as scratch:
        runner=gpu.Runner(Path(scratch),cxx)
        frames,info=acquire(runner,cxx,a.baseline,a.shaders,camera)
        report=analyze(frames,info,camera)
        plate(frames,report,image)
        with output.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)
        require(report['ok'],('FFT viewport or temporal regression',report['checks']))


if __name__=='__main__':
    main()
