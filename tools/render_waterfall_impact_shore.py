"""Show a real waterfall-to-pool resolve against the same authored rock bank and bed."""
import argparse
import json
import math
from pathlib import Path
import struct
import tempfile

from render_water_bench import png, draw_text
from render_waterfall_bank import write_background
from validate_gpu import Runner, quote, require, shader_digest, write_text
import validate_gpu_waterfall_impact as impact


def background(cam):
    colors=[];depth=[]
    for y in range(impact.H):
        line=[];ds=[]
        for x in range(impact.W):
            ray=cam.ray(x,y)
            def plane(axis,height):
                t=(height-cam.eye[axis])/ray[axis] if abs(ray[axis])>1e-7 else -1.
                return t if t>.05 else math.inf
            wall=plane(2,-.55);bed=plane(1,-1.25)
            t=min(wall,bed)
            if not math.isfinite(t):
                line.append((.23,.38,.49,1.));ds.append((1.,0.,0.,1.));continue
            px,py,pz=impact.add(cam.eye,impact.scale(ray,t))
            a,b=(px,py) if wall<bed else (px,pz)
            # World-aligned sandstone layers or submerged stone. The authored
            # color is identical in both variants and never used as a foam mask.
            row=math.floor(b*3.)
            column=math.floor(a*1.6+.37*(row%2))
            grain=.5+.5*math.sin(43*a+11*math.sin(17*b))*math.sin(59*b+2.7*a)
            edge=min((b*3.)%1.,1.-(b*3.)%1.,(a*1.6+.37*(row%2))%1.,1.-(a*1.6+.37*(row%2))%1.)
            seam=.55+.45*min(1.,edge/.045)
            variation=(.72+.13*math.sin(12.9*row+7.4*column)+.18*grain)*seam
            moss=max(0.,min(1.,(.33+.27*math.sin(1.7*a-2.3*b)+.19*math.cos(3.3*b+.8*a)-.38)*4))
            rock=(.22,.17,.125) if wall<bed else (.145,.122,.088)
            green=(.076,.134,.053)
            line.append(tuple(variation*((1.-moss)*c+moss*g) for c,g in zip(rock,green))+(1.,))
            ds.append((cam.raw(t),0.,0.,1.))
        colors.append(line);depth.append(ds)
    return colors,depth


def render_view(r,name,eye,fov):
    cam=impact.Camera(eye,target=(.02,.31,.06),fov=fov)
    scene=impact.Scene(name,eye=eye,packed=True,bottom=.001,sheet_z=-.001)
    geom=r.scratch/(name+'.mesh')
    impact.write_mesh(geom,scene,cam)
    raw=impact.front_depth(r,geom,cam)
    bank,bed=background(cam)
    bg=r.scratch/(name+'-bank.raw'); write_background(bg,bank)
    views=[];linear=[]
    for flag in (0,1):
        src,normals,owners=impact.capture(r,geom,cam,scene,flag)
        target=r.scratch/(name+'-composed-'+str(flag)+'.raw')
        manifest=r.scratch/(name+'-composed-'+str(flag)+'.txt')
        previous=r.last_manifest.read_text(encoding='utf8')
        require(previous.count(quote(r.last_output))==1,'Cannot identify real surface output')
        write_text(manifest,previous.replace(quote(r.last_output),quote(target))+
                   'source_over_background '+quote(bg)+'\n')
        r.call('--render',manifest)
        out=list(struct.iter_unpack('<4f',target.read_bytes()))
        water=[out[y*impact.W:(y+1)*impact.W] for y in range(impact.H)]
        textures=dict(colortex0=water,colortex5=bank,colortex6=bed,depthtex1=bed,depthtex0=raw,
                      colortex7=normals,colortex8=owners,colortex9=[[(.35,0.,0.,1.)]*impact.W for _ in range(impact.H)])
        live=dict(impact.OPTS,WATER_IMPACT_FOAM=flag)
        scene_info=dict(width=impact.W,height=impact.H,uniforms=cam.uniforms(),textures=textures)
        rgb=impact.render_resolve(r,scene_info,live,label=name+' resolve')
        linear.append(rgb)
        displayed=r.render(name+' display',r.pair('final',live),impact.W,impact.H,
                           [('colortex0',rgb,'RGBA16F')])
        views.append([[tuple(round(min(1.,max(0.,c))*255) for c in p[:3]) for p in row] for row in reversed(displayed)])
    # Locate a fixed physical feature regardless of whether a shader revision
    # returns a smooth seam or very few pixels. All variants have the same crop.
    delta=impact.sub((.03,0.,.14),cam.eye)
    dist=impact.dot(delta,cam.forward)
    cx=round(impact.W/2+cam.focal*impact.dot(delta,cam.right)/dist)
    cy=impact.H-1-round(impact.H/2+cam.focal*impact.dot(delta,cam.up)/dist)
    x0=max(0,min(impact.W-160,cx-80));y0=max(0,min(impact.H-46,cy-23))
    changed=[abs(impact.luma(a)-impact.luma(b)) for ra,rb in zip(*linear) for a,b in zip(ra,rb) if a[:3]!=b[:3]]
    require(len(changed)>50 and max(changed)>.02,'Missing visible impact')
    return views,dict(view=name,eye=eye,display_changed=sum(a!=b for ra,rb in zip(*views) for a,b in zip(ra,rb)),
                      linear_changed=len(changed),peak_luma_delta=max(changed),crop_xywh=[x0,y0,160,46])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=impact.compile_glsl.SHADERS)
    p.add_argument('--report',type=Path,required=True);p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    require(not args.report.exists() and not args.plate.exists(),'Use fresh paths')
    impact.compile_glsl.SHADERS=impact.validate_gpu.SHADERS=args.shaders.resolve()
    impact.W,impact.H=480,270
    impact.OPTS.update(WATER_FALLING_STREAKS=2,SKY_STYLE=1,WATER_REFLECTION_STRENGTH=.35)
    digest=shader_digest();data=[];rows=[]
    with tempfile.TemporaryDirectory(prefix='impact-bank-',dir=impact.compile_glsl.ROOT.parent) as tmp:
        r=Runner(Path(tmp),args.cxx);r.face_programs={};r.depth_pair=None
        for label,eye,fov in (('DAYLIGHT',(.79,1.40,3.64),31.),('OBLIQUE',(-1.41,1.21,2.72),25.)):
            (off,on),entry=render_view(r,label,eye,fov)
            header=[[(21,27,34)]* (2*impact.W) for _ in range(20)]
            draw_text(header,5,6,label+' / IMPACT FOAM OFF'); draw_text(header,impact.W+5,6,'IMPACT FOAM ON')
            rows+=header+[a+b for a,b in zip(off,on)]
            header=[[(21,27,34)]* (2*impact.W) for _ in range(18)]
            draw_text(header,5,5,'DETAIL / SAME WORLD POINT / 3X')
            draw_text(header,impact.W+5,5,'DETAIL / SAME WORLD POINT / 3X')
            rows+=header
            x,y,w,h=entry['crop_xywh']
            for ra,rb in zip(off[y:y+h],on[y:y+h]):
                strip=[color for color in ra[x:x+w]+rb[x:x+w] for _ in range(3)]
                rows.extend([strip]*3)
            data.append(entry)
            print(entry,flush=True)
    require(shader_digest()==digest,'Source changed')
    png(args.plate,rows)
    with args.report.open('x',encoding='utf8') as stream:
        json.dump(dict(ok=True,shader_sha256=digest,gl=r.gl,viewport=[impact.W,impact.H],packed_mesh_inset_m=.001,views=data,
                       scope='Native terrain source-over on an authored world-space rock bank and bed, production composite1 and final. Wave detail and falling streaks on. Fog/SSR off; fixed camera and light. Not a Minecraft screenshot.'),stream,indent=2)


if __name__=='__main__':
    main()
