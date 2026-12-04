"""Test visible waterfall/pool contact using actual rasterized water records and composite1."""
import argparse
import copy
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import hashlib
import json
import math
import struct
from pathlib import Path
import tempfile

import compile_glsl
import validate_gpu
from render_water_bench import draw_text, png
from validate_gpu import Runner, require, shader_digest, write_text
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import render_resolve
from validate_water_depth import inverse_matrix, perspective_matrix

W, H = 144, 112
ALPHA = .625
OPTS = dict(IRIS_FEATURE_PER_BUFFER_BLENDING=True,WATER_OPTICS=1,WATER_FOAM=1,
            WATER_WAVES=1,WATER_WAVE_STRENGTH=.6,WATER_WAVE_SPEED=1,WATER_STYLE=1,WATER_SURFACE_DETAIL=1,
            WATER_FLOW=1,WATER_FALLING_STREAKS=0,WATER_FFT=0,WATER_INTERACTIONS=0,
            WATER_UNDERWATER=0,WATER_CELESTIAL_GLINT=0,
            WATER_CAUSTICS=0,WATER_DEPTH_TINT=0,WATER_REFRACTION=0,WATER_SCREEN_REFLECTIONS=0,
            WATER_BIOLUMINESCENCE=0,SKY_STYLE=0,FOG_ENABLED=0,SHADOWS_ENABLED=False)
DEPTH_FS = """#version 330 compatibility
layout(location=0) out vec4 color;
void main(){color=vec4(gl_FragCoord.z,0.,0.,1.);}
"""


def dot(a,b): return sum(x*y for x,y in zip(a,b))
def unit(p): return tuple(x/math.sqrt(dot(p,p)) for x in p)
def add(a,b): return tuple(x+y for x,y in zip(a,b))
def sub(a,b): return tuple(x-y for x,y in zip(a,b))
def scale(a,k): return tuple(k*x for x in a)
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def luma(p): return dot(p[:3],(.2126,.7152,.0722))


class Camera:
    def __init__(self, eye, target=(.07,.12,.12), fov=22.):
        self.eye=eye
        self.forward=unit(sub(target,eye)); self.right=unit(cross(self.forward,(0.,1.,0.)))
        self.up=cross(self.right,self.forward)
        rows=(*[(*v,0.) for v in (self.right,self.up,scale(self.forward,-1.))],(0.,0.,0.,1.))
        self.model=rows
        self.proj=perspective_matrix(fov,W/H,.05,128.)
        self.focal=.5*H/math.tan(math.radians(.5*fov))

    def ray(self,x,y):
        return add(self.forward,add(scale(self.right,(x+.5-W/2)/self.focal),
                                    scale(self.up,(y+.5-H/2)/self.focal)))

    def point(self,x,y,raw):
        distance=self.proj[2][3]/(2.*raw-1.+self.proj[2][2])
        return add(self.eye,scale(self.ray(x,y),distance))

    def raw(self,distance):
        return .5*(1.-self.proj[2][2]+self.proj[2][3]/distance)

    def at_y(self,x,y,height):
        ray=self.ray(x,y)
        distance=(height-self.eye[1])/ray[1] if abs(ray[1])>1e-7 else -1.
        return self.raw(distance) if distance>.05 else 1.

    def uniforms(self,seconds=17.):
        eye=tuple(math.floor(v) for v in self.eye)
        view=lambda q: tuple(dot(r[:3],q) for r in self.model[:3])
        return [('gbufferProjection','m4',matrix_uniform(self.proj)),
                ('gbufferProjectionInverse','m4',matrix_uniform(inverse_matrix(self.proj))),
                ('gbufferModelViewInverse','m4',matrix_uniform(inverse_matrix(self.model))),
                ('upPosition','f3',view((0.,100.,0.))),('sunPosition','f3',view((22.,90.,48.))),
                ('shadowLightPosition','f3',view((22.,90.,48.))),('viewWidth','f1',(W,)),('viewHeight','f1',(H,)),
                ('cameraPositionInt','i3',eye),('cameraPositionFract','f3',sub(self.eye,eye)),
                ('frameTimeCounter','f1',(seconds,)),('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),
                ('isEyeInWater','i1',(0,)),('blindness','f1',(0.,)),('darknessFactor','f1',(0.,)),
                ('rainStrength','f1',(0.,)),('eyeBrightnessSmooth','i2',(240,240)),('fogColor','f3',(.17,.30,.38)),
                ('blendFunc','i4',(770,771,1,771))]


@dataclass(frozen=True)
class Scene:
    label: str
    eye: tuple=(.67,1.47,3.26)
    pool_y: float=0.
    slope: float=0.
    pool_z: float=0.
    sheet_z: float=0.
    bottom: float=0.
    pool_id: int=10001
    sheet_id: int=10006
    sheet: bool=True
    glass: str=''
    barrier: bool=False
    packed: bool=False
    turns: int=0
    light: tuple=(0.,1.)


def rotate_y(p,turns):
    x,y,z=p
    for _ in range(turns%4): x,z=z,-x
    return (x,y,z)


def write_mesh(path,scene,cam,solid_only=False):
    lines=[name+' '+' '.join(map(str,matrix_uniform(matrix))) for name,matrix in
           (('projection',cam.proj),('modelview',cam.model))]
    lm=tuple((.5+15*a)/16 for a in scene.light)
    def quad(corners,centre,normal,material,fluid):
        order=(0,1,2,0,2,3)
        for i in order:
            p=corners[i]
            wp=rotate_y(p,scene.turns);n=rotate_y(normal,scene.turns)
            offset=scale(sub(rotate_y(centre,scene.turns),wp),64.)
            if scene.packed:
                # Iris/Sodium's signed-byte payload is decoded as float by GLSL.
                offset=tuple(math.trunc(c) for c in offset)
                require(all(-128<=c<=127 for c in offset),'Fixture exceeded signed-byte range')
            values=(*sub(wp,cam.eye),*n,*((0,0),(1,0),(1,1),(0,1))[i],*lm,
                    material,fluid,*offset,0.)
            lines.append('vertex '+' '.join(map(str,values)))
    if solid_only:
        # Opaque rail across the lip. The far face is hidden. These three
        # planes supply actual raster depth and color to the prior opaque layer.
        for x in (-1,0):
            center=(x+.5,.5,.5)
            quad([(x,-.25,.125),(x+1,-.25,.125),(x+1,.34,.125),(x,.34,.125)],
                 center,(0.,0.,1.),-1,-1)
            quad([(x,.34,0.),(x,.34,.125),(x+1,.34,.125),(x+1,.34,0.)],
                 center,(0.,1.,0.),-1,-1)
        write_text(path,'\n'.join(lines)+'\n')
        return
    # Integer world cells share their actual center even on a sloped surface.
    for x in range(-2,2):
        for z in range(0,3):
            start=max(scene.pool_z,z)
            if start>=z+1: continue
            corners=[(a,scene.pool_y+scene.slope*b,b) for a,b in
                     ((x,start),(x,z+1),(x+1,z+1),(x+1,start))]
            centre=(x+.5,math.ceil(scene.pool_y)-.5,z+.5)
            quad(corners,centre,unit((0.,1.,-scene.slope)),scene.pool_id,1)
    def wall(glass=False):
        if not scene.sheet and not glass: return
        z=scene.sheet_z
        for x in range(-1,1):
            for cell_y in range(math.floor(scene.bottom),2):
                floor=max(float(cell_y),scene.bottom)
                if floor>=cell_y+1: continue
                corners=[(a,b,z) for a,b in ((x,floor),(x+1,floor),(x+1,cell_y+1),(x,cell_y+1))]
                quad(corners,(x+.5,cell_y+.5,math.ceil(z)-.5),(0.,0.,1.),-1 if glass else scene.sheet_id,-1 if glass else 1)
    if scene.glass=='behind': wall(True)
    wall()
    if scene.glass=='front': wall(True)
    write_text(path,'\n'.join(lines)+'\n')


def capture(r,geom,cam,scene,enabled):
    options=dict(OPTS,WATER_IMPACT_FOAM=enabled)
    if enabled not in r.face_programs: r.face_programs[enabled]=r.pair('gbuffers_water',options)
    pair=r.face_programs[enabled]
    uniforms=cam.uniforms()
    lamp=(.91,.94,1.) if max(scene.light)>0 else (.10,.12,.14)
    tex=[('gtexture',[[ (.20,.40,.46,ALPHA) ]],'RGBA32F'),('lightmap',[[(*lamp,1.)]],'RGBA32F')]
    primary=r.render(scene.label+' capture',pair,W,H,tex,uniforms,
                     optional=[n for n,k,v in uniforms],extra_targets=((1,7,'RGBA32F'),(2,1,'RGBA8')),
                     terrain_mesh=geom,additive_target=2,capture_all=True)
    outputs=[primary]
    for slot in (1,2):
        raw=Path(str(r.last_output)+'.slot'+str(slot)).read_bytes()
        require(len(raw)==W*H*16,'Incomplete attachment in same-draw readback')
        pixels=list(struct.iter_unpack('<4f',raw))
        outputs.append([pixels[y*W:(y+1)*W] for y in range(H)])
    return outputs


def front_depth(r,geom,cam):
    # Same terrain and sorted visible surfaces, independent depth-only fragment readback.
    # Normalize exactly as a 24-bit texture after rasterization.
    if r.depth_pair is None:
        v,_=r.pair('gbuffers_water',dict(OPTS,WATER_IMPACT_FOAM=0))
        f=r.scratch/'front-depth.frag';write_text(f,DEPTH_FS);r.depth_pair=(v,f)
    img=r.render('front depth',r.depth_pair,W,H,uniforms=cam.uniforms(),optional=[n for n,k,v in cam.uniforms()],
                 terrain_mesh=geom)
    quant=lambda x: round(max(0.,min(1.,x))*16777215.)/16777215.
    return [[(quant(p[0]) if p[3]>=0 else 1.,0.,0.,1.) for p in row] for row in img]


def composite(r,cam,scene,captured,front,enabled,debug=0,seconds=17.,rail=None):
    src,normals,owners=captured
    bed=[[(cam.at_y(x,y,-1.45),0.,0.,1.) for x in range(W)] for y in range(H)]
    color=[];opaque=[]
    for y in range(H):
        row=[];back=[]
        for x in range(W):
            # Bed and sky light are authored. Water/side color and all ownership
            # values come back from the actual geometry shader.
            rgb=(.048,.083,.079) if max(scene.light)>0 else (.001,.002,.003)
            if rail is not None and rail[y][x][0]<1.:
                rgb=(.14,.073,.031)
                bed[y][x]=rail[y][x]
            p=src[y][x];a=max(0.,p[3])
            row.append((*tuple(rgb[k]*(1.-a)+a*p[k] for k in range(3)),1.))
            back.append((*rgb,1.))
        color.append(row);opaque.append(back)
    tex=dict(colortex0=color,colortex5=opaque,colortex6=bed,colortex7=normals,colortex8=owners,
             colortex9=[[ (.35,0.,0.,1.) ]*W for _ in range(H)],depthtex0=front,depthtex1=bed)
    opts=dict(OPTS,WATER_IMPACT_FOAM=enabled,WATER_DIAGNOSTIC=debug)
    return render_resolve(r,dict(width=W,height=H,uniforms=cam.uniforms(seconds),textures=tex),opts,
                          label=scene.label+' composite')


def sample_scene(r,scene,debug=False):
    cam=Camera(rotate_y(scene.eye,scene.turns),target=rotate_y((.07,.12,.12),scene.turns))
    mesh=r.scratch/(scene.label+'.mesh')
    write_mesh(mesh,scene,cam)
    depth=front_depth(r,mesh,cam)
    captures=[capture(r,mesh,cam,scene,flag) for flag in (0,1)]
    rail=None
    if scene.barrier:
        fence=r.scratch/'opaque-rail.mesh'
        write_mesh(fence,scene,cam,solid_only=True)
        rail=front_depth(r,fence,cam)
        # Transparent fragments behind the opaque front would fail depth test.
        # Restore the prior opaque records there in both geometry captures.
        for y in range(H):
            for x in range(W):
                if rail[y][x][0]>=1. or rail[y][x][0]>=depth[y][x][0]: continue
                depth[y][x]=rail[y][x]
                for src,surface,owners in captures:
                    src[y][x]=(0.,0.,0.,0.)
                    surface[y][x]=(0.,0.,0.,0.)
                    owners[y][x]=(0.,0.,0.,0.)
    base,on=[composite(r,cam,scene,data,depth,flag,rail=rail) for flag,data in enumerate(captures)]
    _,surface,owner=captures[1]
    visible=side=falling_top=cropped_top=barriers=eligible=0
    distances=[];lifts=[];deltas=[];rgb_delta=[0.,0.,0.];hit_target=0
    gate_pixels=set(); colored=set()
    for y in range(H):
        for x in range(W):
            a,b=base[y][x],on[y][x];o=owner[y][x];rec=surface[y][x]
            code=round(o[0]*255);tag=round(o[3]*255)
            side+=code==254
            falling_top+=code==1 and tag==2
            cropped_top+=code==1 and tag==3
            barriers+=code==255
            require(all(math.isfinite(v) for v in (*a,*b)) and a[3]==b[3],scene.label+': invalid color/alpha')
            if code==1 and tag==0:
                visible+=1
                pt=rotate_y(cam.point(x,y,depth[y][x][0]),-scene.turns);distance=pt[2]-scene.sheet_z
                eligible+=0.01<=distance<=.36 and abs(pt[0])<.95
                if .045<=distance<=.23 and abs(pt[0])<.72: gate_pixels.add((x,y))
            if a[:3]!=b[:3]:
                require(code==1 and tag==0,scene.label+': foam escaped ordinary receiver')
                pt=rotate_y(cam.point(x,y,depth[y][x][0]),-scene.turns)
                colored.add((x,y))
                distances.append(pt[2]-scene.sheet_z);lifts.append(pt[1]-scene.pool_y-scene.slope*pt[2])
                deltas.append(luma(b)-luma(a))
                hit_target+=.01<=distances[-1]<=.36 and abs(pt[0])<.95
                for k in range(3): rgb_delta[k]+=b[k]-a[k]
    if distances:
        require(min(distances)>=-.015 and max(distances)<=.39 and max(map(abs,lifts))<.003,
                scene.label+': altered color escapes contact band '+str((min(distances),max(distances),lifts[:2])))
    missing=gate_pixels-colored
    enclosed=set(missing)
    boundary=[v for v in missing if any((v[0]+i,v[1]+j) not in gate_pixels for i,j in ((-1,0),(1,0),(0,-1),(0,1)))]
    for xy in boundary: enclosed.discard(xy)
    while boundary:
        x,y=boundary.pop()
        for p in ((x+1,y),(x-1,y),(x,y-1),(x,y+1)):
            if p in enclosed: enclosed.remove(p);boundary.append(p)
    result=dict(interior_target=len(gate_pixels),interior_changed=len(gate_pixels&colored),
                enclosed_hole_pixels=len(enclosed),scene=scene.label,eye=cam.eye,world_face=rotate_y((0.,0.,1.),scene.turns),
                packed_midblock=scene.packed,mesh_bottom_m=scene.bottom,ordinary_receiver_pixels=visible,
                sole_sheet_pixels=side,tagged_falling_top=falling_top,blocked_pixels=barriers,cropped_optical_top=cropped_top,
                geom_target_pixels=eligible,changed_inside_target=hit_target,changed_rgb=len(distances),
                mean_changed_linear_rgb_delta=[v/max(1,len(deltas)) for v in rgb_delta],
                nearest_m=min(distances,default=None),farthest_m=max(distances,default=None),
                max_abs_luma_change=max(map(abs,deltas),default=0.),mean_luma_change=sum(deltas)/max(1,len(deltas)))
    view=(base,on)
    if debug:
        dbg0,dbg1=[composite(r,cam,scene,data,depth,flag,debug=3) for flag,data in enumerate(captures)]
        marked=sum(a!=b for ra,rb in zip(dbg0,dbg1) for a,b in zip(ra,rb))
        result['diagnostic_coverage_changed']=marked
        raised=[b[0]-a[0] for ra,rb in zip(dbg0,dbg1) for a,b in zip(ra,rb) if a!=b]
        result['mean_changed_foam_coverage_increase']=sum(raised)/max(1,len(raised))
        result['peak_foam_coverage_increase']=max(raised,default=0.)
        require(marked>100,'Foam diagnostic failed '+scene.label)
        later=composite(r,cam,scene,captures[1],depth,1,seconds=17.17)
        result['animated_contact_pixels']=sum(later[y][x]!=on[y][x] and on[y][x]!=base[y][x] for y in range(H) for x in range(W))
    return result,view


def plate(path,views):
    def byte(v):
        v=max(0.,min(1.,v))
        return round(255*(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055))
    rows=[[(20,25,31)]*(3*W) for _ in range(18)]
    draw_text(rows,3,5,'WATERFALL FOOT / ACTUAL GEOMETRY AND COMPOSITE')
    for label,(off,on) in views:
        head=[[(20,25,31)]*(3*W) for _ in range(16)]
        for i,name in enumerate((label+' OFF','CONTACT FOAM','ABS LUMA X6')): draw_text(head,i*W+2,3,name)
        rows+=head
        for ra,rb in zip(reversed(off),reversed(on)):
            rows.append([tuple(byte(v) for v in p[:3]) for p in ra+rb]+[
                (byte(6*abs(luma(b)-luma(a))),)*3 for a,b in zip(ra,rb)])
    png(path,rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    parser.add_argument('--pilot',action='store_true',help='Run only a single physical contact scene')
    parser.add_argument('--only',nargs='+',help='Select named fixture scenes')
    args=parser.parse_args()
    require(not args.report.exists() and not args.plate.exists(),'Provide fresh paths')
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    digest=shader_digest()
    cases=[(Scene('straight'),True),(Scene('reverse-angle',eye=(-1.3,1.8,3.)),True),
           (Scene('slope',slope=-1./9),True),(Scene('suspended',bottom=.30),False),
           (Scene('trim-2cm',bottom=.020),False),(Scene('trim-2cm-oblique',bottom=.020,eye=(-1.3,1.8,3.)),False),
           (Scene('visible-rail',barrier=True),False),(Scene('eighth-gap',pool_z=.125),False),
           (Scene('packed-rim-trim',pool_z=.020,packed=True,bottom=.001,sheet_z=-.001),False),
           (Scene('packed-rim-trim-oblique',pool_z=.020,packed=True,bottom=.001,sheet_z=-.001,eye=(-1.3,1.8,3.)),False),
           (Scene('pool-gap',pool_z=.23),False),(Scene('distinct-base',pool_y=-1./9),False),
           (Scene('perspective-overlap',sheet_z=-2.,bottom=-.9),False),
           (Scene('glass-front',glass='front'),False),(Scene('glass-back',glass='behind'),False),
           (Scene('falling-top',pool_id=10006),False),(Scene('side-of-still',sheet_id=10001),False),
           (Scene('pool-alone',sheet=False),False),(Scene('dark',light=(0.,0.)),None),
           (Scene('distant',eye=(3.02,6.61,14.67),bottom=.001,sheet_z=-.001,packed=True),False),
           (Scene('torch',light=(.85,0.),bottom=.001,sheet_z=-.001,packed=True),True)]
    for turns in range(4):
        cases.append((Scene('packed-join-'+str(turns),sheet_z=-.001,bottom=.001,packed=True,turns=turns),True))
    cases.extend([(Scene('packed-trim',sheet_z=-.001,bottom=.020,packed=True),False),
                  (Scene('packed-trim-oblique',sheet_z=-.001,bottom=.020,packed=True,eye=(-1.3,1.8,3.)),False)])
    # Check packed vertices before the idealized surfaces so a decoder
    # regression is visible early in the full native run.
    cases.sort(key=lambda item: not item[0].packed)
    if args.pilot: cases=[(Scene('straight'),True)]
    if args.only:
        cases=[item for item in cases if item[0].label in args.only]
        require(len(cases)==len(set(args.only)),'Unknown fixture name')
    records=[];views=[]
    with tempfile.TemporaryDirectory(prefix='waterfall-impact-render-',dir=compile_glsl.ROOT.parent) as work:
        r=Runner(Path(work),args.cxx);r.face_programs={};r.depth_pair=None
        def run_case(spec):
            scene,positive=spec
            local=copy.copy(r)
            local.face_programs={};local.depth_pair=None;local.sequence=0
            with tempfile.TemporaryDirectory(prefix=scene.label+'-',dir=work) as d:
                local.scratch=Path(d)
                result,images=sample_scene(local,scene,debug=scene.label=='straight')
            print(scene.label,result,flush=True)
            if positive: require(result['changed_rgb']>80 and result['max_abs_luma_change']>.001,scene.label+' inactive')
            if scene.label.startswith('packed-rim-trim'):
                require(result['cropped_optical_top']>200,'Expected optically valid cropped pool top')
            if positive is False: require(result['changed_rgb']==0,scene.label+' false positive')
            if positive is None: require(result['mean_luma_change']<=1e-6,scene.label+' emitted light in a cave')
            return scene,local.gl,result,images
        # Each process owns its raster inputs and GL context; these are image checks, not timings.
        driver=None
        with ThreadPoolExecutor(max_workers=3) as pool:
            for scene,gl,result,images in pool.map(run_case,cases):
                driver=driver or gl
                require(driver==gl,'Driver changed between cases')
                records.append(result)
                if scene.label in ('straight','reverse-angle','slope','suspended','glass-front','dark'):
                    views.append((scene.label.upper(),images))
    require(shader_digest()==digest,'Source changed during validation')
    plate(args.plate,views)
    data=dict(ok=True,shader_sha256=digest,gl=driver,viewport=[W,H],scenes=records,
              scope='Real terrain vertices and production water shader at both settings, GPU additive normalized-byte ownership and overwrite surface data, independent matching 24-bit front-depth raster, production composite1. Synthetic light, horizontal opaque bed and far-to-near geometry. No Minecraft world, hidden flow connectivity or FPS inference.')
    with args.report.open('x',encoding='utf8') as stream:json.dump(data,stream,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
