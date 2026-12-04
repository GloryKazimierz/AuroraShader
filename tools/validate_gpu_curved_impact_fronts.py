"""Compare actual straight/curved impact normals and beauty on a fixed oblique waterfall."""
import argparse
import copy
import json
import math
from pathlib import Path
import statistics
import tempfile

import validate_gpu_impact_bank_rays as bank
from render_water_bench import draw_text,png

imp=bank.imp
W,H=448,208
TIMES=(17.,17.1)
TAU=2.*math.pi
FOCAL=360/math.tan(math.radians(35.))
LABELS=('straight','curved')


def angular_delta(a,b):
    return math.atan2(math.sin(a-b),math.cos(a-b))


def project(cam,p):
    v=imp.sub(p,cam.eye); d=imp.dot(v,cam.forward)
    return (W/2-.5+cam.focal*imp.dot(v,cam.right)/d,
            H/2-.5+cam.focal*imp.dot(v,cam.up)/d)


def slope_at(recs,cam,x,z):
    u,v=project(cam,(x,0.,z));i=math.floor(u);j=math.floor(v)
    imp.require(0<=i<W-1 and 0<=j<H-1,'Fixed world probe left camera crop')
    tu,tv=u-i,v-j
    taps=(recs[j][i],recs[j][i+1],recs[j+1][i],recs[j+1][i+1])
    imp.require(all(n[3]==1. for n in taps),'Rejected world probe')
    w=((1-tu)*(1-tv),tu*(1-tv),(1-tu)*tv,tu*tv)
    view=tuple(sum(f*n[k] for n,f in zip(taps,w)) for k in range(3))
    world=tuple(sum(cam.model[j][k]*view[j] for j in range(3)) for k in range(3))
    return (-world[0]/world[1], -world[2]/world[1])


def column_phase(data,cam,x):
    # Fit a single outward 0.25 m harmonic to the actual GPU slope across the
    # constant-amplitude part of the profile. Phase and amplitude are both free.
    cc=cs=ss=yc=ys=0.
    for j in range(31):
        z=.11+.18*j/30
        _,y=slope_at(data,cam,x,z)
        c=math.cos(TAU*4*z);s=math.sin(TAU*4*z)
        cc+=c*c;cs+=c*s;ss+=s*s;yc+=y*c;ys+=y*s
    norm=cc*ss-cs*cs
    a=(ss*yc-cs*ys)/norm;b=(cc*ys-cs*yc)/norm
    return math.atan2(-b,a),math.hypot(a,b)


def expected(x,t,kind):
    bend=0.
    if kind=='curved':
        bend=.72*math.sin(TAU*(93./128*x+.25*t))+.28*math.sin(TAU*(211./128*x-.5*t))
    return -TAU*2.5*t+bend


def percentile(seq,frac):
    return sorted(seq)[round((len(seq)-1)*frac)]


def use(path):
    imp.compile_glsl.SHADERS=imp.validate_gpu.SHADERS=path
    return imp.shader_digest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--straight',required=True,type=Path);p.add_argument('--curved',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path);p.add_argument('--plate',required=True,type=Path)
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    imp.require(not args.report.exists() and not args.plate.exists(),'Use fresh outputs')
    bank.W=imp.W=W;bank.H=imp.H=H
    imp.OPTS.update(bank.FLAGS)
    roots=[args.straight.resolve(),args.curved.resolve()]
    original_uniforms=bank.uniforms
    anchor_offset=0
    def scene_uniforms(cam,seconds,lamp):
        u={n:(n,k,v) for n,k,v in original_uniforms(cam,seconds,lamp)}
        # Aim a broad sun lobe slightly off the camera axis. Keep the same
        # world-space sun for both camera positions, both implementations and phases.
        light=imp.unit((-.26,.52,-.82))
        view=tuple(imp.dot(row[:3],light) for row in cam.model[:3])
        u['shadowLightPosition']=('shadowLightPosition','f3',view)
        u['sunPosition']=('sunPosition','f3',view)
        u['rainStrength']=('rainStrength','f1',(.48,))
        n,k,value=u['cameraPositionInt'];u[n]=(n,k,(value[0]+anchor_offset,value[1],value[2]))
        return list(u.values())
    bank.uniforms=scene_uniforms
    # Visible last texel of the curtain lies at x=1; the pool extends to x=2.
    eyes=[(1.05,1.60,3.48),(1.12,1.60,3.455)]
    cams=[imp.Camera(eye,target=(.23,0.,.15),fov=math.degrees(2*math.atan(.5*H/FOCAL))) for eye in eyes]
    xx=[-.76+i*.025 for i in range(68)]
    sources={k:use(path) for k,path in zip(LABELS,roots)}
    result=dict(ok=True,sources=sources,viewport=[W,H],eyes=eyes,fixed_world_samples_x=xx,phases={},shift={},endpoints={})
    visual={};fixed={};normals={};hits={};pool_regions={}
    radius=lambda xs:math.sqrt(statistics.mean(v*v for v in xs))
    with tempfile.TemporaryDirectory(prefix='curve-ray-compare-',dir=args.report.resolve().parent) as work:
        r=imp.Runner(Path(work),args.cxx)
        for ci,cam in enumerate(cams):
            scene=imp.Scene('end-view-'+str(ci),eye=cam.eye,packed=True,bottom=.001,sheet_z=-.001)
            cached=None
            for kind,path in zip(LABELS,roots):
                use(path)
                loc=copy.copy(r);loc.face_programs={};loc.depth_pair=None
                with tempfile.TemporaryDirectory(prefix=kind+'-',dir=work) as localdir:
                    loc.scratch=Path(localdir);loc.sequence=0;loc.observer=bank.observed_source()
                    # The base implementation is also drawn at the slightly
                    # rotated camera to triangulate true projection jitter.
                    inputs=bank.fbo_inputs(loc,scene,cam,1,.038)
                    if cached is None:cached=inputs
                    else:
                        for key in ('colortex0','colortex7','colortex8','depthtex0'):
                            imp.require(inputs[key]==cached[key],'Producer mismatch for '+key)
                    region={}
                    for y in range(H):
                        for x in range(W):
                            if round(inputs['colortex8'][y][x][0]*255)!=1:continue
                            pos=cam.point(x,y,inputs['depthtex0'][y][x][0])
                            if abs(pos[1])<.002 and .045<pos[2]<.43:region[x,y]=pos
                    pool_regions[ci]=region
                    for ti,t in enumerate(TIMES if ci==0 else TIMES[:1]):
                        out=bank.solve(loc,inputs,cam,1,'sun',seconds=t)
                        name=kind+'_'+str(ci)+'_'+str(ti)
                        n=out[2];w=out[0]
                        phi=[column_phase(n,cam,x) for x in xx]
                        error=[angular_delta(a,expected(x,t,kind)) for x,(a,b) in zip(xx,phi)]
                        variation=[angular_delta(a,-TAU*2.5*t) for a,b in phi]
                        tangent=[slope_at(n,cam,x,z)[0] for x in xx for z in (.115,.135,.155,.175,.195,.215,.235,.255)]
                        result['phases'][name]=dict(rms_phase_error_radians=radius(error),p95_abs_phase_error_radians=percentile([abs(q) for q in error],.95),
                                rms_tangential_slope=radius(tangent),peak_tangential_slope=max(map(abs,tangent)),
                                cross_section_warp_peak_to_peak_m=(max(variation)-min(variation))/(TAU*4),
                                min_fitted_slope=min(b for a,b in phi),max_fitted_slope=max(b for a,b in phi),
                                actual_world_column_phase=variation)
                        imp.require(max(map(abs,error))<.15,'Wave phase disagrees with actual world orientation: '+name)
                        if kind=='straight':imp.require(max(map(abs,tangent))<1e-4,'Straight mode changed tangent')
                        else:imp.require(radius(tangent)>.002 and (max(variation)-min(variation))>.7,'No measured cross-front bending')
                        fixed[kind,ci,ti]=[slope_at(n,cam,x,z) for x in xx for z in (.10,.13,.16,.19,.22,.25,.28)]
                        normals[kind,ci,ti]=n
                        if ci==0:
                            visual[kind,ti]=w
                            hits[kind,ti]=(out[1],out[3])
                        if ci==0 and kind=='curved' and ti==0:
                            # The terrain and camera are translated together by 128
                            # blocks in X, hence their relative geometry is identical.
                            anchor_offset=128
                            translated=bank.solve(loc,inputs,cam,1,'sun',seconds=t)
                            anchor_offset=0
                            snap=bank.solve(loc,inputs,cam,1,'sun',seconds=t+4)
                            for key,alternate in (('world_x_plus_128',translated),('clock_plus_four_seconds',snap)):
                                result[key]={n0:max(max(abs(u-v) for u,v in zip(a,b)) for ra,rb in zip(out[i],alternate[i]) for a,b in zip(ra,rb))
                                             for n0,i in (('beauty',0),('accepted_ssr',1),('optical_normal',2),('glint',3))}
                                imp.require(max(result[key].values())<1e-5,key+' probe changed')
                        print(name,result['phases'][name]['rms_phase_error_radians'],result['phases'][name]['cross_section_warp_peak_to_peak_m'],flush=True)
                    r.gl=loc.gl
        result['gl']=r.gl
    for kind in LABELS:
        a=fixed[kind,0,0];b=fixed[kind,1,0]
        errors=[math.hypot(p[0]-q[0],p[1]-q[1]) for p,q in zip(a,b)]
        result['shift'][kind]=dict(fixed_world_slope_rms_delta=radius(errors),p95_fixed_world_slope_delta=percentile(errors,.95))
    for j,t in enumerate(TIMES):
        region=pool_regions[0]
        n0=normals['straight',0,j];n1=normals['curved',0,j]
        v0,v1=visual['straight',j],visual['curved',j]
        h0,g0=hits['straight',j];h1,g1=hits['curved',j]
        inside=outside=screen_changed=texshift=outside_differences=0; glint_positions=[];cross_diff=[];nearest_spill=[]
        for (x,y),world in region.items():
            if abs(world[0])<.90:
                inside+=1;screen_changed+=bank.difference(v0[y][x],v1[y][x])>2e-4
                if min(h0[y][x][2],h1[y][x][2])>.60:
                    texshift+=h0[y][x][:2]!=h1[y][x][:2]
                if abs(g1[y][x][3]-g0[y][x][3])>.002:glint_positions.append(world[0])
                cross_diff.append(bank.difference(n0[y][x],n1[y][x]))
            if world[0]>1.035:
                outside+=1
                outside_differences+=bank.difference(v0[y][x],v1[y][x])>1e-6 or bank.difference(n0[y][x],n1[y][x])>1e-6
            if 1.<world[0]<=1.035 and bank.difference(n0[y][x],n1[y][x])>1e-6:nearest_spill.append(world[0]-1.)
        imp.require(inside>400 and outside>40 and outside_differences==0 and texshift>100 and len(glint_positions)>200,'Invalid endpoint or insufficient optical response')
        result['endpoints'][str(t)]=dict(interior=inside,beauty_changed=screen_changed,confident_ssr_hit_texels_moved=texshift,
                changed_glint= len(glint_positions),changed_glint_extent_x_m=[min(glint_positions),max(glint_positions)],
                tested_past_lip_35mm=outside,changed_past_lip_35mm=outside_differences,
                furthest_sub35mm_endpoint_delta_m=max(nearest_spill,default=0.),max_normal_delta=max(cross_diff))
    for kind in LABELS:
        a,b=(result['phases'][kind+'_0_'+str(t)]['actual_world_column_phase'] for t in (0,1))
        travel=[.0625-(q-p)/(8*math.pi) for p,q in zip(a,b)]
        result['shift'][kind]['outward_crest_travel_100ms_m']=dict(minimum=min(travel),mean=statistics.mean(travel),maximum=max(travel))
        imp.require(min(travel)>.04 and max(travel)<.09,'Unexpectedly stationary or reversed optical wave')
    for axis,path in zip(LABELS,roots):imp.require(use(path)==sources[axis],'Shader changed during readback')
    result['scope']='Production mode-zero optical normals and beauty, valid packed physical water curtain ending at x=1; same synthetic bright patterned wall and directional light. Cropped perspective equivalent to 720p. Fixed world reprojection from two close cameras and two controlled phases, not a temporal filter or a Minecraft capture. Four second and 128 metre tests translate relative geometry and frozen optical inputs.'
    rows=[]
    for j,t in enumerate(TIMES):
        images=[bank.bytes_image(visual[k,j]) for k in LABELS]
        head=[[(19,26,32)]*(2*W) for _ in range(21)]
        for k,label in enumerate(('STRAIGHT','CURVED')):draw_text(head,k*W+8,6,label+' / '+str(t)+' S / SAME LIGHT')
        rows+=head+[a+b for a,b in zip(*images)]
        # Crop by a packed world-space contact point, same image source both sides.
        cx,cy=project(cams[0],(.12,0.,.18));cy=H-1-round(cy)
        x0=max(0,min(W-224,round(cx)-112));y0=max(0,min(H-36,cy-18))
        lead=[[(19,26,32)]*(2*W) for _ in range(15)];draw_text(lead,8,4,'DETAIL / NATIVE PIXELS 2X');rows+=lead
        for a,b in zip(images[0][y0:y0+36],images[1][y0:y0+36]):
            line=[p for p in a[x0:x0+224]+b[x0:x0+224] for _ in range(2)]
            rows.extend([line]*2)
    png(args.plate,rows)
    args.report.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')

if __name__=='__main__':
    main()
