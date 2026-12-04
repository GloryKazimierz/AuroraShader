"""Native waterfall-contact optics: mode-zero hit texels, beauty, and solar/lunar BRDF."""
import argparse
import copy
import json
import math
from pathlib import Path
import statistics
import struct
import tempfile
from concurrent.futures import ThreadPoolExecutor
import validate_gpu_waterfall_impact as imp
from render_water_bench import draw_text,png
from render_waterfall_bank import write_background
from validate_gpu import quote
from validate_gpu_water_transport import FORMATS
from validate_water_depth import inverse_matrix

SCENES=('snell','contact','glass','pool','dark-bank','clarity','near-occluder')
W,H=320,192
FOCAL=360/math.tan(math.radians(35))
FLAGS=dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_STYLE=1,WATER_WAVES=1,
           WATER_WAVE_STRENGTH=0.,WATER_WAVE_SPEED=1,WATER_FOAM=0,WATER_IMPACT_FOAM=0,
           WATER_DIAGNOSTIC=0,WATER_REFRACTION=0,WATER_SCREEN_REFLECTIONS=1,WATER_REFLECTION_STRENGTH=.35,
           WATER_REFLECTION_STEPS=64,WATER_TRACE_TILES=0,SKY_STYLE=0,WATER_CELESTIAL_GLINT=0,
           SHADOWS_ENABLED=False,FOG_ENABLED=0,WATER_FALLING_STREAKS=0,WATER_SURFACE_DETAIL=1)
GLOB='''
vec4 observedHit=vec4(-1.0,-1.0,0.0,0.0);
vec4 observedRefraction=vec4(-1.0,-1.0,0.0,0.0);
vec4 observedNormal=vec4(0.0);
vec4 observedGlint=vec4(0.0);
layout(location=1) out vec4 captureRay;
layout(location=2) out vec4 captureOpticsNormal;
layout(location=3) out vec4 captureGlint;
layout(location=4) out vec4 captureRefraction;
'''

def observed_source():
    src=imp.compile_glsl.expand(imp.compile_glsl.SHADERS/'composite1.fsh')
    src=src.replace('#version 330 compatibility','#version 330 compatibility\n'+GLOB,1)
    for needle,replacement in (
        ('vec3 reflectedDirection = reflect(-towardEye, normal);','observedNormal=vec4(normal,1.0);'),
        ('vec3 filteredRadiance = waterFilteredReflectionRadiance','observedHit=vec4(vec2(hitPixel),hitConfidence,float(steps));'),
        ('vec3 green=waterRefractedTransport', 'observedRefraction=vec4(vec2(greenHit.pixel),greenHit.confidence,greenHit.pathLength);'),
        ('vec3 color=scene+exposure*light;','observedGlint=vec4(n,exposure);')
    ):
        imp.require(needle in src,'Production expression moved: '+needle)
        src=src.replace(needle,replacement+'\n'+needle)
    at=src.rfind('}')
    return src[:at]+'captureRay=observedHit;captureOpticsNormal=observedNormal;captureGlint=observedGlint;captureRefraction=observedRefraction;\n'+src[at:]


def unpack(path):
    data=list(struct.iter_unpack('<4f',path.read_bytes()))
    imp.require(len(data)==W*H,'Incomplete GPU pixel readback')
    return [data[y*W:(y+1)*W] for y in range(H)]


def fbo_inputs(r,scene,cam,flag,wall):
    geom=r.scratch/(scene.label+'.mesh')
    if not hasattr(r,'raw_depth'):
        imp.write_mesh(geom,scene,cam)
        r.raw_depth=imp.front_depth(r,geom,cam)
    options=dict(FLAGS,WATER_IMPACT_RIPPLES=flag)
    r.face_programs[flag]=r.pair('gbuffers_water',options)
    src,norm,owner=imp.capture(r,geom,cam,scene,flag)
    water_manifest=r.last_manifest.read_text(encoding='utf8')
    water_output=r.last_output
    # Physical front-facing wall and opaque underwater bed are rasterized
    # analytically into the existing W1 snapshot as a deterministic test asset.
    # Geometry, material and ownership inputs for the actual water remain native.
    if not hasattr(r,'bank'):
        if scene.label=='near-occluder':
            railmesh=r.scratch/'opaque-rail.mesh'
            imp.write_mesh(railmesh,scene,cam,solid_only=True)
            r.rail=imp.front_depth(r,railmesh,cam)
        bank=[];bed=[]
        for y in range(H):
            rr=[];dd=[]
            for x in range(W):
                d=cam.ray(x,y)
                tw=(-wall-cam.eye[2])/d[2] if d[2]<0 else math.inf
                bed_y=-.20 if scene.label=='snell' else -1.45
                tb=(bed_y-cam.eye[1])/d[1] if d[1]<0 else math.inf
                if scene.label=='snell' and cam.eye[1]+d[1]*tw<0.:tw=math.inf
                t=min(tw,tb);wx,wy,wz=imp.add(cam.eye,imp.scale(d,t))
                if tw<=tb:
                    # Bright ore seams and masonry provide identifiable source
                    # texels. Submerged rock is distinct from the sunlit bank.
                    row=math.floor(wy*25.); col=math.floor(wx*7.+.48*(row%2))
                    shade=.34+.09*math.sin(3.3*row+2.1*col)+.035*math.sin(30*wx+13*wy)
                    seam=(wy*25.)%1.>.77
                    color=(1.9,1.47,.75) if seam else (shade,shade*.72,shade*.46)
                    if wy<0: color=(.065,.10,.105)
                else:
                    if scene.label=='snell':
                        pebble=(math.floor((wx+.13*wz)*31.)+math.floor(wz*31.))%2
                        color=(.29,.33,.23) if pebble else (.032,.057,.051)
                    else: color=(.06,.085,.093)
                opaque_depth=round(cam.raw(t)*16777215.)/16777215.
                if hasattr(r,'rail') and r.rail[y][x][0]<opaque_depth:
                    opaque_depth=r.rail[y][x][0];color=(.13,.071,.040)
                rr.append((*color,1.));dd.append((opaque_depth,0.,0.,1.))
            bank.append(rr);bed.append(dd)
        r.bank,r.bed=bank,bed
        r.bg=r.scratch/'bank.raw'
        write_background(r.bg,r.bank)
    target=r.scratch/('native-color-'+str(flag)+'.raw')
    manifest=r.scratch/('source-over-'+str(flag)+'.txt')
    imp.require(water_manifest.count(quote(water_output))==1,'Bad source-over capture')
    imp.write_text(manifest,water_manifest.replace(quote(water_output),quote(target))+
                   'source_over_background '+quote(r.bg)+'\n')
    r.call('--render',manifest)
    front=[[d if d[0]<b[0] else b for d,b in zip(rd,rb)] for rd,rb in zip(r.raw_depth,r.bed)]
    beauty=unpack(target)
    if hasattr(r,'rail'):
        for y,rr in enumerate(r.rail):
            for x,record in enumerate(rr):
                if record[0]>=r.raw_depth[y][x][0] or record[0]>r.bed[y][x][0]:continue
                # Translucent geometry behind an opaque rail would fail the
                # game's depth test. Only the already rendered opaque record
                # remains in front there for both option variants.
                beauty[y][x]=r.bank[y][x]
                norm[y][x]=owner[y][x]=(0.,0.,0.,0.)
    return dict(colortex0=beauty,colortex5=r.bank,colortex6=r.bed,colortex7=norm,colortex8=owner,
                colortex9=[[ (.35,0.,0.,1.) ]*W for _ in range(H)],depthtex0=front,depthtex1=r.bed)


def uniforms(cam,seconds,lamp):
    u={name:(name,kind,v) for name,kind,v in cam.uniforms(seconds)}
    elev=math.radians(25.)
    direction=(0.,math.sin(elev),-math.cos(elev))
    toview=lambda vec:tuple(imp.dot(row[:3],vec) for row in cam.model[:3])
    light=toview(direction)
    sun=tuple(-c for c in light) if lamp in ('moon','new') else light
    u.update(shadowLightPosition=('shadowLightPosition','f3',light),sunPosition=('sunPosition','f3',sun),
             moonPhase=('moonPhase','i1',(4 if lamp=='new' else 0,)))
    return list(u.values())


def solve(r,inputs,cam,flag,lamp,seconds=17.,watched=True,ssr=True,snell=0):
    options=dict(imp.OPTS,**{})
    options.update(FLAGS,WATER_IMPACT_RIPPLES=flag,WATER_CELESTIAL_GLINT=int(lamp!='off'),WATER_SCREEN_REFLECTIONS=int(ssr))
    options['WATER_REFRACTION']=snell
    if not ssr:options['WATER_REFLECTION_STRENGTH']=0.
    pair=r.pair('composite1',options,wrapper=r.observer if watched else None)
    if snell:
        from validate_gpu_water_planar import prepare_tiles
        up=tuple(cam.model[i][1] for i in range(3))
        info=dict(width=W,height=H,textures=inputs,uniforms=uniforms(cam,seconds,lamp),up=up)
        inputs=prepare_tiles(r,info,options)
    tex=[(n,t,FORMATS[n]) for n,t in inputs.items()]
    uni=uniforms(cam,seconds,lamp)
    out=r.render('actual composite1 beauty',pair,W,H,tex,uni,optional=list(inputs)+[n for n,k,v in uni],
                 extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F'),(3,3,'RGBA32F'),(4,4,'RGBA32F')) if watched else (),
                 capture_all=watched)
    return (out,*(unpack(Path(str(r.last_output)+'.slot'+str(i))) for i in range(1,5))) if watched else out


def gate(cam,inputs):
    regions={}
    for y in range(H):
        for x in range(W):
            o=inputs['colortex8'][y][x]
            if round(o[0]*255)!=1 or o[3]!=0:continue
            wx,wy,wz=cam.point(x,y,inputs['depthtex0'][y][x][0])
            if abs(wx)>.85 or abs(wy)>.002:continue
            if .10<wz<.23: regions[x,y]='inner'
            elif .365<wz<.445: regions[x,y]='outer'
            elif .48<wz<.9: regions[x,y]='distant'
    return regions


def difference(a,b):
    return max(abs(x-y) for x,y in zip(a[:3],b[:3]))


def compare_case(r,label,pilot,wide,wall):
    eye=(.018,1.6,.15+1.6/math.tan(math.radians(25)))
    cam=imp.Camera(eye,target=(.018,0.,.15),fov=math.degrees(2*math.atan(.5*H/FOCAL)))
    scene=imp.Scene(label,eye=eye,sheet=label!='pool',glass='front' if label=='glass' else '',
                    light=(0.,0.) if label=='dark-bank' else (0.,1.),packed=True,bottom=.001,sheet_z=-.001)
    inputs=[fbo_inputs(r,scene,cam,f,wall) for f in (0,1)]
    regions=gate(cam,inputs[1])
    if label=='snell':
        out=[solve(r,inputs[f],cam,f,'off',ssr=False,snell=1) for f in (0,1)]
        paired=shifted=changed=0;peak=0.;peak_rgb=0.
        for (x,y),region in regions.items():
            if region not in ('inner','outer'): continue
            q,p=[v[4][y][x] for v in out]
            if min(p[2],q[2])<.20:continue
            paired+=1
            distance=math.hypot(q[0]-p[0],q[1]-p[1]);peak=max(peak,distance);shifted+=distance>0
            delta=difference(out[0][0][y][x],out[1][0][y][x]);peak_rgb=max(peak_rgb,delta);changed+=delta>1e-5
        result=dict(scene=label,paired_proven_bed_hits=paired,changed_original_refraction_texels=shifted,
                    peak_original_refraction_texel_shift=peak,changed_transmission_rgb=changed,peak_transmission_rgb=peak_rgb)
        imp.require(shifted>20 and changed>50,'Snell true optics missing '+str(result))
        imp.require(all(a[3]==b[3] for row,col in zip(out[0][0],out[1][0]) for a,b in zip(row,col)),'Snell changed alpha')
        print(result,flush=True)
        return result,{'SNELL / CHECKER BED':(bytes_image(out[0][0]),bytes_image(out[1][0]))}
    frames=[solve(r,inputs[f],cam,f,'off') for f in (0,1)]
    reports={}
    gallery={}
    for region in ('inner','outer','distant'):
        pts=[xy for xy,which in regions.items() if which==region]
        changes=[];shift=[];usable=0;max_conf=0.;slope=[]
        for x,y in pts:
            a,b=[v[0][y][x] for v in frames]
            imp.require(a[3]==b[3],'Water alpha changed')
            changes.append(difference(a,b))
            q,p=[v[1][y][x] for v in frames]
            if min(q[2],p[2])>.60 and min(q[0],p[0])>=0:
                usable+=1;shift.append(math.hypot(p[0]-q[0],p[1]-q[1]));max_conf=max(max_conf,min(p[2],q[2]))
            a,b=[v[2][y][x] for v in frames]
            slope.append(difference(a,b))
        reports[region]=dict(receiver=len(pts),rgb_changed=sum(z>2e-5 for z in changes),
                finite_hit_pairs=usable,changed_hit_pairs=sum(z>0 for z in shift),peak_hit_texel_shift=max(shift,default=0),
                peak_confidence=max_conf,peak_linear_rgb=max(changes,default=0),peak_normal_delta=max(slope,default=0))
    off,on=[frame[0] for frame in frames]
    imp.require(all(p[3]==q[3] and all(math.isfinite(v) for v in (*p,*q)) for row,col in zip(off,on) for p,q in zip(row,col)),
                'Nonfinite color or changed alpha')
    if wide and label in ('contact','dark-bank'):
        for band in ('inner','outer'):
            m=reports[band]
            imp.require(m['changed_hit_pairs']>30 and m['rgb_changed']>30 and m['peak_hit_texel_shift']>=1,
                        label+' lost '+band+' reflected-wall motion '+str(m))
    if label=='clarity':
        # Separate the reflected contribution from the same radiance transported
        # without reflection. Sort by the opaque texel the actual trace selected;
        # compare accepted bright mineral seams with adjacent darker rock.
        contrast=[]
        for f in (0,1):
            transmission=solve(r,inputs[f],cam,f,'off',watched=False,ssr=False)
            bright=[];dark=[]
            for (x,y),band in regions.items():
                if band!='inner':continue
                sx,sy,confidence,_=frames[f][1][y][x]
                if confidence<.75 or sx<0 or sy<0:continue
                source=r.bank[int(sy)][int(sx)]
                contribution=imp.luma(frames[f][0][y][x])-imp.luma(transmission[y][x])
                if imp.luma(source)>.9:bright.append(contribution)
                elif .09<imp.luma(source)<.55:dark.append(contribution)
            imp.require(min(len(bright),len(dark))>30,'Missing visible textured seams')
            contrast.append(dict(ripple=f,bright=len(bright),dark=len(dark),contrast=statistics.mean(bright)-statistics.mean(dark)))
        imp.require(min(v['contrast'] for v in contrast)>.001,'Reflected bank lost its stripe contrast')
        reports['trace_matched_reflected_contrast']=contrast
        reports['contrast_ratio_enabled_to_flat']=contrast[1]['contrast']/contrast[0]['contrast']
        gallery['MINERAL SEAMS']=(bytes_image(off),bytes_image(on))
    if label=='contact':
        s=reports['inner'];imp.require(s['changed_hit_pairs']>100 and s['rgb_changed']>100 and s['peak_hit_texel_shift']>=2,'Missing controlled reflected bank movement: '+str(s))
        # Independent normal beauty confirms the observation taps do not produce the color change.
        uninstrumented=[solve(r,inputs[f],cam,f,'off',watched=False) for f in (0,1)]
        max_err=max(difference(p,q) for measured,beauty in zip(frames,uninstrumented) for ra,rb in zip(measured[0],beauty) for p,q in zip(ra,rb))
        reports['beauty_recompile_max_error']=max_err
        gallery['BANK REFLECTION']=(bytes_image(uninstrumented[0]),bytes_image(uninstrumented[1]))
        imp.require(max_err<=.002,'Output modification altered native beauty')
        if not pilot:
            cx,cy=W//2,H//2
            crest=solve(r,inputs[1],cam,1,'off',seconds=17.2)
            reports['central_pixel']=dict(xy=[cx,cy],world=cam.point(cx,cy,inputs[1]['depthtex0'][cy][cx][0]),
                    flat_hit=frames[0][1][cy][cx],animated_hit_17=frames[1][1][cy][cx],animated_hit_17_2=crest[1][cy][cx])
            # Synthetic nonunit alpha is injected only into colortex0. Keep the
            # actual RGB and eligible opaque W1 snapshot exactly identical.
            test=dict(inputs[1]);test['colortex0']=[[(*p[:3],.375 if (x//4)%2 else .75) for x,p in enumerate(row)] for row in inputs[1]['colortex0']]
            alpha_probe=solve(r,test,cam,1,'off',watched=False)
            imp.require(all(v[3]==p[3] for ra,rb in zip(test['colortex0'],alpha_probe) for v,p in zip(ra,rb)), 'Fractional-alpha control changed')
            reports['fractional_scene_alpha_values']=[.375,.75]
            illumination={}
            for lamp in ('sun','moon','new'):
                lit=[solve(r,inputs[f],cam,f,lamp) for f in (0,1)]
                delta=[];expos=[];same_normal=0
                for (x,y),region in regions.items():
                    if region!='inner':continue
                    a,b=(im[0][y][x] for im in lit);u,v=(im[0][y][x] for im in frames)
                    delta.append(max(abs((b[k]-v[k])-(a[k]-u[k])) for k in range(3)))
                    point=lit[1][3][y][x]
                    if point[3]>0:
                        same_normal+=difference(point,lit[1][2][y][x])<1e-5
                    expos.append(abs(lit[1][3][y][x][3]-lit[0][3][y][x][3]))
                if lamp in ('sun','moon'):
                    gallery[lamp.upper()+' GLINT']=(bytes_image(lit[0][0]),bytes_image(lit[1][0]))
                illumination[lamp]=dict(changed_glint_only=sum(z>2e-5 for z in delta),peak_glint_only=max(delta),
                                        peak_exposure_delta=max(expos),same_glint_and_reflection_normal=same_normal)
                if lamp in ('sun','moon'):imp.require(max(delta)>.001 and same_normal>100,'Missing actual '+lamp+' glint')
                else:imp.require(max(delta)<1e-6,'Unexpected new-moon radiance')
            reports['lighting']=illumination
    exterior=exterior_changed=0
    for y in range(H):
        for x in range(W):
            if round(inputs[1]['colortex8'][y][x][0]*255)==1 and inputs[1]['colortex8'][y][x][3]==0.:continue
            exterior+=1;exterior_changed+=off[y][x]!=on[y][x]
    imp.require(exterior_changed==0,'Modified a nonreceiver')
    if label in ('glass','pool','near-occluder'):
        imp.require(all(x['rgb_changed']==0 and x['changed_hit_pairs']==0 for x in reports.values()),'Rejected subject modified')
    imp.require(reports['distant']['rgb_changed']==0,'Unrelated water modified')
    reports['outside_ordinary_receiver']={'pixels':exterior,'changed':exterior_changed}
    print(label,reports,flush=True)
    if label in ('glass','pool','near-occluder'):
        gallery[label.upper()]=(bytes_image(off),bytes_image(on))
    if label=='dark-bank':gallery['DARK POOL / LIT BANK']=(bytes_image(off),bytes_image(on))
    return dict(scene=label,**reports),gallery


def bytes_image(img):
    def display(v):
        s=v/(1.+max(0.,v))
        return round(255*min(1.,max(0.,1.055*s**(1/2.4)-.055 if s>.0031308 else 12.92*s)))
    return [[tuple(display(c) for c in p[:3]) for p in row] for row in reversed(img)]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=imp.compile_glsl.SHADERS)
    p.add_argument('--report',type=Path,required=True);p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--only',nargs='+',choices=SCENES,help='Only selected fixture names')
    p.add_argument('--wall',type=float,default=.04,help='Opaque stone offset behind the curtain, metres')
    p.add_argument('--wide',action='store_true',help='Assert the .36-.46 m exterior and unlit receiver bending a visible bank')
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    imp.require(not args.report.exists() and not args.plate.exists(),'Use new output names')
    imp.W,imp.H=W,H
    imp.OPTS.update(FLAGS)
    imp.compile_glsl.SHADERS=imp.validate_gpu.SHADERS=args.shaders.resolve()
    digest=imp.shader_digest()
    rows=[];results=[]
    with tempfile.TemporaryDirectory(prefix='waterfall-optical-ray-',dir=imp.compile_glsl.ROOT.parent) as tmp:
        r=imp.Runner(Path(tmp),args.cxx)
        r.observer=observed_source()
        def execute(label):
            local=copy.copy(r);local.face_programs={};local.depth_pair=None;local.sequence=0
            with tempfile.TemporaryDirectory(prefix=label+'-',dir=tmp) as d:
                local.scratch=Path(d)
                data,panels=compare_case(local,label,args.pilot,args.wide,args.wall)
                return data,panels,local.gl
        scenes=('contact',) if args.pilot else SCENES
        if args.only:scenes=tuple(dict.fromkeys(args.only))
        with ThreadPoolExecutor(max_workers=2) as pool:
            for data,panels,gl in pool.map(execute,scenes):
                results.append(data)
                for label,(a,b) in panels.items():
                    head=[[(21,26,32)]*(2*W) for _ in range(18)]
                    draw_text(head,6,5,label+' / RIPPLES OFF');draw_text(head,W+6,5,'RIPPLES ON / SAME CAMERA')
                    rows+=head+[x+y for x,y in zip(a,b)]
                    zoom_head=[[(21,26,32)]*(2*W) for _ in range(16)]
                    draw_text(zoom_head,5,4,'DETAIL / SAME PIXELS / 4X');draw_text(zoom_head,W+5,4,'DETAIL / SAME PIXELS / 4X')
                    rows+=zoom_head
                    start=W//2-W//8
                    for ra,rb in zip(a[H//2-15:H//2+12],b[H//2-15:H//2+12]):
                        strip=[pix for pix in ra[start:start+W//4]+rb[start:start+W//4] for _ in range(4)]
                        rows.extend([strip]*4)
    imp.require(imp.shader_digest()==digest,'Shaders changed')
    png(args.plate,rows)
    args.report.write_text(json.dumps(dict(ok=True,shader_sha256=digest,gl=gl,viewport=[W,H],
        wall_behind_curtain_m=args.wall,equivalent_pinhole='320x192 center crop from 1280x720, 70 degree FOV; eye height 1.6m, pitch 25 degrees',
        scope='Native packed gbuffers_water and actual composite1 in production diagnostic mode zero. Temporary extra outputs tap the unmodified accepted hit, final reflection normal and glint exposure expressions. Authored bank/bed and synthetic light; no Minecraft, FPS or full-screen frame claim.',scenes=results),indent=2,allow_nan=False),encoding='utf8')

if __name__=='__main__':
    main()
