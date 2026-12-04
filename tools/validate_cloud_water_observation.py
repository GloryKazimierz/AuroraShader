"""Inspect actual cloud draws and application of a celestial halo to a flat lake."""
import argparse
import json
import math
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import compile_glsl as cg
import validate_gpu as gpu
import validate_gpu_waterfall_impact as terrain
from render_water_bench import png,display_rows,draw_text
from validate_gpu_water_transport import render_resolve, smooth
from validate_iris_water_patch import archived_tree
from validate_lake_sky_halo import display
from validate_water_depth import perspective_matrix
from validate_gpu_depth import matrix_uniform

W,H=192,112
PITCH=7.
FOV=60.
FAR=1024.
BASE=dict(WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True,SCENE_COLOR_MODE=1,WATER_STYLE=1,
          SKY_STYLE=1,SKY_BLEND=1.,WATER_REFLECTION_STRENGTH=.35,WATER_SCREEN_REFLECTIONS=0,
          WATER_CELESTIAL_GLINT=0,WATER_FOAM=0,WATER_REFRACTION=0,WATER_WAVES=0,WATER_FLOW=0,
          WATER_IMPACT_RIPPLES=0,WATER_TRACE_TILES=0,WATER_AURORA_REFLECTION=0,
          CLOUD_STYLE=1,CLOUD_COLOR_STRENGTH=.6,CLOUD_FOG=0,FOG_ENABLED=0,AURORA_ENABLED=0,BLOOM_ENABLED=0)


def cam(height, virtual=False):
    p=math.radians(-PITCH if virtual else PITCH)
    eye=(0.,-height if virtual else height,0.)
    target=terrain.add(eye,(0.,-math.sin(p),-math.cos(p)))
    c=terrain.Camera(eye,target,FOV)
    c.proj=perspective_matrix(FOV,W/H,.1,FAR)
    return c


def scene_uniforms(c):
    u={n:(k,v) for n,k,v in c.uniforms()}
    alt=math.radians(14.)
    sun=(0.,math.sin(alt),-math.cos(alt))
    light=tuple(terrain.dot(sun,r[:3]) for r in c.model[:3])
    for name in ("sunPosition","shadowLightPosition"):
        u[name]=("f3",light)
    u.update(moonPosition=("f3",tuple(-x for x in light)),moonPhase=("i1",(0,)),
             renderStage=("i1",(4,)),skyColor=("f3",(.27,.48,.76)))
    u["gbufferModelView"]=("m4",matrix_uniform(c.model))
    return [(n,k,v) for n,(k,v) in u.items()]


def project(c,point):
    delta=terrain.sub(point,c.eye)
    forward=terrain.dot(delta,c.forward)
    if forward<=.1:return None
    return (W/2.+c.focal*terrain.dot(delta,c.right)/forward,
            H/2.+c.focal*terrain.dot(delta,c.up)/forward)


def extract(runner,slot):
    raw=Path(str(runner.last_output)+".slot"+str(slot)).read_bytes()
    values=list(struct.iter_unpack("<4f",raw))
    return [values[y*W:(y+1)*W] for y in range(H)]


def cloud_sheet_mesh(c,alt,path,gap=None,keep_strip=False):
    # A finite cloud underside, with a modeled open slot between adjacent blocks.
    # Keep the same solid angles for both cloud-height fixtures.
    factor=alt/128.
    patches=[(-150.,-12.,-670.,-375.), (12.,135.,-645.,-405.), (-55.,-12.,-239.,-207.)]
    if gap is not None:
        # Slit only in the left cloud. No material/camera parameters change.
        a,b,z0,z1=patches[0]
        lo,hi=gap
        gpu.require(z0<lo<hi<z1,"Hole must be strictly inside the cloud")
        patches=[(a,b,z0,lo),(a,b,hi,z1),*([(a,b,lo,hi)] if keep_strip else []),*patches[1:]]
    lines=[n+" "+" ".join(map(str,matrix_uniform(m))) for n,m in (("projection",c.proj),("modelview",c.model))]
    for x0,x1,z0,z1 in patches:
        corners=[(x0*factor,alt,z0*factor),(x1*factor,alt,z0*factor),
                 (x1*factor,alt,z1*factor),(x0*factor,alt,z1*factor)]
        for i in (0,1,2,0,2,3):
            pos=terrain.sub(corners[i],c.eye)
            lines.append("vertex "+" ".join(map(str,(*pos,0.,-1.,0.,.5,.5,.5/16,15.5/16,0.,0.,0.,0.,0.,0.))))
    path.write_text("\n".join(lines)+"\n",encoding="ascii")
    return path


def cloud_draw(runner,c,alt,alpha,case,glass=False,neutral=False,gap=None,keep_strip=False):
    mesh=cloud_sheet_mesh(c,alt,runner.scratch/(case+".mesh"),gap,keep_strip)
    prog="gbuffers_water" if glass else "gbuffers_clouds"
    options={**BASE,"CELESTIAL_GLOW":0, "CLOUD_COLOR_STRENGTH":0. if neutral else .6}
    source=cg.expand(cg.SHADERS/(prog+".fsh"))
    gpu.require(source.count("void main() {")==1,"Missing cloud observation site")
    marker="    // RGB only: alpha coverage, discard and surface-data attachments stay unchanged."
    gpu.require(source.count(marker)==1,"Missing post-discard geometry site")
    source=source.replace("void main() {","layout(location=3) out vec4 observedDepth;\nvoid main() {",1)
    source=source.replace(marker,"    observedDepth=vec4(gl_FragCoord.z,0.,0.,1.);\n"+marker,1)
    tex=[("gtexture",[[(.71,.74,.78,alpha)]],"RGBA32F")]
    if glass:tex.append(("lightmap",[[(1.,1.,1.,1.)]],"RGBA32F"))
    u=scene_uniforms(c)
    route=((1,7,"RGBA32F"),(2,1,"RGBA8"),(3,2,"RGBA32F")) if glass else ((1,1,"RGBA8"),(3,2,"RGBA32F"))
    rgba=runner.render(case,runner.pair(prog,options,source),W,H,tex,u,terrain_mesh=mesh,extra_targets=route,
                       optional=[n for n,_,_ in tex+u],capture_all=True)
    return rgba,extract(runner,3),extract(runner,2 if glass else 1)


def sky(runner,c,glow):
    u=scene_uniforms(c)
    return runner.render("Upper sky",runner.pair("gbuffers_skybasic",dict(BASE,CELESTIAL_GLOW=glow,WATER_OPTICS=0)),
                         W,H,uniforms=u,optional=[n for n,_,_ in u])


def over(fg,bg):
    return tuple(fg[i]*fg[3]+bg[i]*(1.-fg[3]) for i in range(3))+(1.,)


def water_scene(c,background,cloud,depth,owner,present,write_depth):
    tex={n:[] for n in ("colortex0","colortex5","colortex6","colortex7","colortex8","colortex9","depthtex0","depthtex1")}
    mask=[]
    norm=tuple(r[1] for r in c.model[:3])
    for y in range(H):
        rows={n:[] for n in tex};exists=[]
        for x in range(W):
            ray=c.ray(x,y)
            t=-c.eye[1]/ray[1] if ray[1]<-1e-7 else math.inf
            tb=-(c.eye[1]+2.25)/ray[1] if ray[1]<-1e-7 else math.inf
            water=.1<t<FAR and tb<FAR
            empty=(0.,0.,0.,0.)
            if water:
                f,b=c.raw(t),c.raw(tb);surface=(*norm,f);owned=(1/255.,0.,1.,0.)
                w1=(.028,.038,.052,1.);color=(.030,.046,.057,1.)
            else:
                f=b=1.;surface=empty;owned=empty;w1=empty;color=background[y][x]
                if present and cloud[y][x][3]>0.:
                    color=over(cloud[y][x],color);owned=owner[y][x]
                    if write_depth:f=depth[y][x][0]
            vals={"colortex0":color,"colortex5":w1,"colortex6":(b,0.,0.,1.),"colortex7":surface,
                  "colortex8":owned,"colortex9":(.3,0.,0.,1.),"depthtex0":(f,0.,0.,1.),"depthtex1":(b,0.,0.,1.)}
            for n in tex:rows[n].append(vals[n])
            exists.append(water)
        mask.append(exists)
        for n in tex:tex[n].append(rows[n])
    return dict(width=W,height=H,textures=tex,uniforms=scene_uniforms(c)),mask


def classify(c,v,alt,observed,actual_depth,virtual,mask):
    proof=[];stats=dict(oracle_cloud=0,angular_false_cloud=0,angular_missed_cloud=0,verified=0,
                        false_positive_verified=0,edge_or_unknown_on_true_cloud=0,offscreen=0,offscreen_oracle_cloud=0)
    for y in range(H):
        row=[]
        for x in range(W):
            r=v.ray(x,H-1-y)
            ref=virtual[H-1-y][x][3]>0.
            good=False
            if mask[y][x] and r[1]>.008:
                pos=terrain.add(v.eye,terrain.scale(r,(alt-v.eye[1])/r[1]))
                uv=project(c,pos);angular=project(c,terrain.add(c.eye,terrain.scale(r,400.)))
                stats["oracle_cloud"]+=ref
                def sample(p):
                    if p is None:return False
                    xx,yy=map(math.floor,p)
                    return 0<=xx<W and 0<=yy<H and observed[yy][xx][3]>.0
                naive=sample(angular)
                stats["angular_false_cloud"]+=bool(naive and not ref)
                stats["angular_missed_cloud"]+=bool(not naive and ref)
                if uv is None or not(.5<=uv[0]<W-.5 and .5<=uv[1]<H-.5):
                    stats["offscreen"]+=1
                    stats["offscreen_oracle_cloud"]+=ref
                else:
                    xx,yy=math.floor(uv[0]-.5),math.floor(uv[1]-.5)
                    good=all(observed[yy+j][xx+i][3]>0. and actual_depth[yy+j][xx+i][3]==1.
                             and abs(c.point(xx+i,yy+j,actual_depth[yy+j][xx+i][0])[1]-alt)<.11
                             for i in (0,1) for j in (0,1))
                stats["verified"]+=good
                stats["false_positive_verified"]+=bool(good and not ref)
                stats["edge_or_unknown_on_true_cloud"]+=bool(ref and not good)
            row.append(good)
        proof.append(row)
    gpu.require(stats["false_positive_verified"]==0 and stats["verified"]>100,str(stats))
    gpu.require(stats["angular_false_cloud"]+stats["angular_missed_cloud"]>20,"Missing parallax negative control")
    gpu.require(stats["offscreen_oracle_cloud"]>15,"Need virtual-camera-only cloud geometry")
    return stats,proof


def flat_mirror_share(c,x,y):
    if not (1<=x<W-1 and 1<=y<H-1):return 0.
    r=c.ray(x,y)
    if r[1]>=0.:return 0.
    mu=-r[1]/math.sqrt(terrain.dot(r,r))
    path=2.25/mu
    tb=-(c.eye[1]+2.25)/r[1]
    q=smooth(0.,2.,min(x+.5,y+.5,W-x-.5,H-y-.5))*smooth(.03,.12,mu)*(1.-smooth(48.,64.,path))
    for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
        nr=c.ray(x+dx,y+dy)
        if nr[1]>=0.:return 0.
        nb=-(c.eye[1]+2.25)/nr[1]
        if nb>FAR:return 0.
        q*=1.-smooth(max(.25,path*.05),max(.5,path*.15),abs(nb-tb))
    return q*.35*(.02+.98*(1.-mu)**5)


def run_case(runner,alt,alpha,ssr,rows_for_plate):
    global BASE
    c,v=cam(4.),cam(4.,True)
    real,dep,owner=cloud_draw(runner,c,alt,alpha,"actual")
    mirrored,_,_=cloud_draw(runner,v,alt,alpha,"mirrored")
    opts={**BASE,"WATER_SCREEN_REFLECTIONS":ssr}
    virtual_sky=[sky(runner,v,flag) for flag in (0,1)]
    actual_sky=[sky(runner,c,flag) for flag in (0,1)]
    lake=[[],[]]
    for flag in (0,1):
        for cloudy in (False,True):
            data,wet=water_scene(c,actual_sky[flag],real,dep,owner,cloudy,True)
            lake[flag].append(render_resolve(runner,data,dict(opts,CELESTIAL_GLOW=flag)))
    cloud_on=lake[1][1];clear=lake[1][0]
    # Cloud depth write varies by incoming rendering state; verify that even
    # with depth preserved instead of replaced, the lower receiver is unchanged.
    no_z,_=water_scene(c,actual_sky[1],real,dep,owner,True,False)
    no_z=render_resolve(runner,no_z,dict(opts,CELESTIAL_GLOW=1))
    projection,proven=classify(c,v,alt,real,dep,mirrored,wet)
    dscene=None
    if ssr:
        data,_=water_scene(c,actual_sky[1],real,dep,owner,True,True)
        dscene=render_resolve(runner,data,dict(opts,WATER_DIAGNOSTIC=2))
    filtered,_=water_scene(c,actual_sky[1],real,dep,owner,True,True)
    for yy in range(H):
        for xx in range(W):
            if wet[yy][xx] and (xx%5)==0:filtered["textures"]["colortex8"][yy][xx]=(1.,0.,0.,0.)
    blocked=render_resolve(runner,filtered,dict(opts,CELESTIAL_GLOW=1))
    blocked_count=0;mirror_error=0.;valid=0;leak=0.;excess=0.;other=0;screen_delta=0.;plate_lake=[]
    for y in range(H):
        row=[]
        for x in range(W):
            if wet[y][x]:
                gpu.require(all(lake[k][0][y][x]==lake[k][1][y][x] for k in (0,1))
                            and no_z[y][x]==cloud_on[y][x],"Unexpected cloud response at water")
                baseline=max(cloud_on[y][x][k]-lake[0][1][y][x][k] for k in range(3))
                if proven[y][x] and baseline>.0001:
                    cpx=mirrored[H-1-y][x]
                    delta=[virtual_sky[1][H-1-y][x][k]-virtual_sky[0][H-1-y][x][k] for k in range(3)]
                    after=[a-b for a,b in zip(over(cpx,virtual_sky[1][H-1-y][x]),over(cpx,virtual_sky[0][H-1-y][x]))]
                    gpu.require(max(abs(after[k]-(1.-cpx[3])*delta[k]) for k in range(3))<1e-7,
                                "Independent cloud blend disagrees with sky transmittance")
                    if dscene is not None:
                        r,g,b=dscene[y][x][:3]
                        if not (r==0. and abs(g-.6)<.01 and abs(b-.6)<.01):other+=1;row.append((18,22,26));continue
                    share=flat_mirror_share(c,x,y)
                    err=max(abs((cloud_on[y][x][k]-lake[0][1][y][x][k])-share*delta[k]) for k in range(3))
                    mirror_error=max(mirror_error,err)
                    if x%5==0:
                        gpu.require(blocked[y][x]==struct.unpack("<4f",struct.pack("<4f",*filtered["textures"]["colortex0"][y][x])),"Glass-marked water received a halo")
                        blocked_count+=1
                    valid+=1;leak=max(leak,baseline);excess=max(excess,baseline*cpx[3])
                    row.append((255,155,35));continue
            else:screen_delta=max(screen_delta,max(abs(a-b) for a,b in zip(clear[y][x][:3],cloud_on[y][x][:3])))
            row.append((22,29,37))
        plate_lake.append(row)
    gpu.require(valid>80 and excess>.0005 and screen_delta>.025,(valid,excess,screen_delta))
    gpu.require(mirror_error<3e-5 and blocked_count>10,(mirror_error,blocked_count))
    if rows_for_plate is not None:
        oracle=[[over(mirrored[y][x],virtual_sky[1][y][x]) for x in range(W)] for y in range(H)]
        rows_for_plate.append((str(int(alt))+" M",display(runner,oracle,opts),
                               display(runner,cloud_on,opts),list(reversed(plate_lake))))
    return dict(cloud_height_over_lake_m=alt,cloud_alpha=alpha,screen_reflections=ssr,projection=projection,
                certified_water_pixels_with_halo=valid,non_unresolved_excluded=other,
                max_observed_halo_under_cloud=leak,max_excess_after_opacity=excess,
                real_view_cloud_changed_max_rgb=screen_delta,flat_mirror_max_clear_sky_error=mirror_error,blocked_receiver_pixels=blocked_count,all_lake_color_cloudy_clear_exact=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--revision",default="5c76d0a935b1b641d5ba733d7809642e0e0753d0")
    ap.add_argument("--report",required=True,type=Path);ap.add_argument("--plate",required=True,type=Path)
    args=ap.parse_args();out=args.report.resolve();plate=args.plate.resolve()
    gpu.require(not out.exists() and not plate.exists(),"Use fresh outputs")
    terrain.W,terrain.H=W,H
    with tempfile.TemporaryDirectory(dir=out.parent,prefix="cloud-check-") as tmp:
        work=Path(tmp);revision,repo=archived_tree(work,args.revision)
        cg.SHADERS=gpu.SHADERS=repo/"shaders";cg.expand.cache_clear();digest=gpu.shader_digest()
        r=gpu.Runner(work,shutil.which("g++"));fig=[];cases=[]
        for alt,opacity,ssr in ((128.,1.,0),(128.,.65,1),(32.,1.,1)):
            metrics=run_case(r,alt,opacity,ssr,fig if opacity==1. else None)
            cases.append(metrics);print(metrics,flush=True)
        c=cam(4.)
        cloud,z,owner=cloud_draw(r,c,128.,.65,"identity-cloud",neutral=True)
        glass,gz,gowner=cloud_draw(r,c,128.,.65,"identity-glass",glass=True,neutral=True)
        coincident=sum(cloud[y][x][3]>0. and cloud[y][x]==glass[y][x] and owner[y][x]==gowner[y][x] and z[y][x]==gz[y][x]
                       for y in range(H) for x in range(W))
        gpu.require(coincident>100,"Need real indistinguishable water/other transparent records")
        board=[[(14,22,28)]*(3*W) for _ in range(2*(H+18)+18)]
        for j,text in enumerate(("VIRTUAL SKY WITH CLOUD","ACTUAL WATER AND SKY","VERIFIED HALO LEAK")):
            draw_text(board,j*W+3,3,text)
        for j,(label,*tiles) in enumerate(fig):
            top=18+j*(H+18);draw_text(board,3,top,label)
            for col,tile in enumerate(tiles):
                for yy,line in enumerate(tile): board[top+14+yy][col*W:(col+1)*W]=line
        png(plate,board)
        data=dict(ok=True,reference_commit=revision,shader_sha256=digest,driver=r.gl,
                  dimensions=[W,H],camera_height=4.,cases=cases,identical_cloud_glass_records=coincident,
                  scope="Production native gbuffers_clouds, gbuffers_water, gbuffers_skybasic, composite1 and final, finite authored planar cloud faces and flat lake. Independent mirrored camera and CPU standard source-alpha composition. No Minecraft run or off-screen cloud inference. The orange map marks only read-back cloud surface with all four real camera samples on its plane and active halo at the water pixel.")
    with out.open("x",encoding="utf8") as f:json.dump(data,f,indent=2,allow_nan=False)

if __name__=="__main__":main()
