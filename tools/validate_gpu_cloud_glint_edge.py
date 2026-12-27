"""Fixed-world glint regression as a real viewport boundary crosses the light.

The horizontal lake and the indexed 12 m cloud grid stay fixed. Pan a 136 px
wide window vertically over one overscan capture. Its top is the actual texture
edge for each composite draw. Rays retain 1280 by 720 pixel spacing; the window
is not a 1280 by 720 display. Probe the same world-space water patch every time.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import tempfile
from unittest.mock import patch

import validate_gpu_cloud_glints as glints

o,cell,T=glints.o,glints.cell,glints.T
require=o.gpu.require
ANGLE=14.
SUN=(0.,math.sin(math.radians(ANGLE)),-math.cos(math.radians(ANGLE)))
MARGINS=(-.5,.5,1.5,4.5,8.5,12.5,17.5,32.5)


def viewport(camera,full_height,bottom,height):
    # Off-axis crop preserves both sample spacing and the depth convention.
    result=copy.copy(camera)
    result.proj=[list(row) for row in camera.proj]
    for k in range(4):
        result.proj[1][k]=(full_height/height*camera.proj[1][k]
            + ((full_height-2*bottom)/height-1)*camera.proj[3][k])
    result.ray=lambda x,y:camera.ray(x,y+bottom)
    return result


def project_y(camera,direction,height):
    view=tuple(T.dot(row[:3],direction) for row in camera.model[:3])
    return .5*height*(1.+T.dot(camera.proj[1][:3],view)/(-view[2]))


def fixed_world(runner):
    c,v,z,crop=glints.optics.display_cameras(1280,720,ANGLE)
    _,_,w,h=crop
    # Register the solar direction at a row center in the common overscan.
    seed=project_y(c,SUN,h)
    cam=viewport(c,h,seed-math.floor(seed)-.5,h)
    # Center the expected hit in a cell; suppress all authored cloud holes.
    target_z=-(cell.ALT+c.eye[1])/math.tan(math.radians(ANGLE))
    with patch.object(cell,'occupied',return_value=True), patch.object(cell,'OX',cell.CELL*.5), \
            patch.object(cell,'OZ',target_z+cell.CELL*.5), \
            patch.object(glints.optics,'display_cameras',return_value=(cam,v,z,crop)):
        data,wet,_,options,_=glints.produce(runner,1.,2,angle=ANGLE)
    seed=project_y(cam,SUN,h)
    require(abs(seed-math.floor(seed)-.5)<1.e-6,'Solar direction not centered')
    height=2*int(seed/2.)
    cy=int(project_y(cam,(0.,-SUN[1],SUN[2]),h))
    patch_pixels=[(x,y) for y in range(cy-4,cy+5) for x in range(w//2-6,w//2+6)]
    nearest=h
    observed={(w//2,math.floor(seed))}
    for x,y in patch_pixels:
        require(wet[y][x],'Expected a lake receiver')
        point=cell.at(cam,cam.ray(x,y),0.)
        hit=T.add(point,T.scale(SUN,cell.ALT/SUN[1]))
        target_y=project_y(cam,T.sub(hit,cam.eye),h)
        hit_view=tuple(T.dot(row[:3],T.sub(hit,cam.eye)) for row in cam.model[:3])
        target_x=.5*w*(1.+T.dot(cam.proj[0][:3],hit_view)/(-hit_view[2]))
        observed.add((math.floor(target_x),math.floor(target_y)))
        nearest=min(nearest,seed+min(MARGINS)-target_y)
    # Read the actual deferred records before any pan. Require an opaque source
    # both at the angular seed and at every projected receiver intersection.
    for x,y in observed:
        record=data['textures']['colortex7'][y][x]
        require(record[3]<0 and math.floor((-record[2]-1.)/65536.)==255,('Missing opaque source',x,y,record))
    require(nearest>8.,('Receiver cloud point left the image',nearest))
    return cam,data,options,w,h,height,seed,patch_pixels,nearest,len(observed)


def frame(runner,basis,margin):
    cam,all_data,options,w,h,height,seed,pixels,_,_=basis
    bottom=round(seed+margin)-height
    require(0<=bottom<=h-height,'Overscan too small for the shifted viewport')
    c=viewport(cam,h,bottom,height)
    require(abs(height-project_y(c,SUN,height)-margin)<1.e-6,'Misregistered screen edge')
    o.W=o.terrain.W=w
    o.H=o.terrain.H=height
    tex={n:t[bottom:bottom+height] for n,t in all_data['textures'].items()}
    u=o.scene_uniforms(c)  # fixed sun and moon; only projection and viewport change
    for name,scale in (('shadowProjection',.001),('shadowModelView',1.)):
        u.append((name,'m4',tuple((1. if i==15 else scale) if i%5==0 else 0. for i in range(16))))
    tex['shadowtex1']=[[(1.,0.,0.,1.)]*8 for _ in range(8)]
    data=dict(width=w,height=height,textures=tex,uniforms=u)
    normal,base,direct=glints.observe(runner,data,options)
    if margin==8.5:
        uninstrumented=o.render_resolve(runner,data,options)
        err=max(abs(a-b) for pv,pn in zip(uninstrumented,normal) for v,n in zip(pv,pn) for a,b in zip(v,n))
        require(err<2.e-5,('Measurement changed production output',err))
    energy=source=peak=0.
    measured=[]
    for x,ref_y in pixels:
        y=ref_y-bottom
        require(1<=y<height-1 and base[y][x][3]==1.,'Lost fixed water patch')
        require(max(abs(a-b) for a,b in zip(c.ray(x,y),cam.ray(x,ref_y)))<1.e-12,'Ray mismatch')
        outgoing=[a-b for a,b in zip(normal[y][x][:3],base[y][x][:3])]
        incoming=direct[y][x][:3]
        require(max(incoming)>1.,'Expected a visibly lit receiver')
        require(normal[y][x][3]==tex['colortex0'][y][x][3],'Water alpha changed')
        measured.append(sum(outgoing)/sum(incoming))
        source+=sum(incoming)
        energy+=sum(outgoing)
        peak=max(peak,max(outgoing))
    width=min(max(4.,.035*abs(c.proj[1][1])*height*.5),max(4.,min(96.,.125*min(w,height))))
    t=min(1.,max(0.,(margin-.5)/width))
    target=1.-t*t*(3.-2.*t)
    return dict(margin_px=margin,glint_ratio=energy/source,incident_rgb_sum=source,
                outgoing_rgb_sum=energy,outgoing_peak=peak,width_px=width,target_ratio=target,
                max_pixel_error=max(abs(v-target) for v in measured))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--expect-pop',action='store_true',help='Require the old one-pixel discontinuity')
    args=parser.parse_args()
    out=args.report.resolve()
    require(not out.exists(),'Supply a new report path')
    o.cg.SHADERS=o.gpu.SHADERS=args.shaders.resolve()
    o.cg.expand.cache_clear()
    digest=o.gpu.shader_digest()
    glints.FORMATS['shadowtex1']='R32F'
    with tempfile.TemporaryDirectory(prefix='glint-pan-',dir=out.parent) as tmp:
        r=glints.quad.make_runner(Path(tmp))
        world=fixed_world(r)
        rows=[]
        for distance in MARGINS:
            row=frame(r,world,distance)
            rows.append(row)
            print(f"{distance:5.1f} px  retained {row['glint_ratio']:.8f}  target {row['target_ratio']:.8f}",flush=True)
        ratio=[a['glint_ratio'] for a in rows]
        jump=abs(ratio[0]-ratio[1])
        spread=max(abs(a['incident_rgb_sum']/rows[0]['incident_rgb_sum']-1.) for a in rows)
        require(spread<.0005,('Unobstructed glint changed during projection pan',spread))
        require(abs(ratio[0]-1.)<1.e-5 and abs(ratio[-1])<1.e-5,'Invalid interior or offscreen behavior')
        if args.expect_pop:
            require(jump>.99,'Old edge jump not reproduced')
        else:
            require(max(a['max_pixel_error'] for a in rows)<2.e-5,'Incorrect edge response')
            require(all(b<=a+1.e-5 for a,b in zip(ratio,ratio[1:])),'Non-monotone transmission')
        require(o.gpu.shader_digest()==digest,'Shader tree changed during test')
        result=dict(shader_sha256=digest,driver=r.gl,scope=__doc__,expect_pop=args.expect_pop,
                    viewport_px=[world[3],world[5]],fixed_water_pixels=len(world[7]),
                    min_target_margin_px=world[8],opaque_source_pixels=world[9],incident_relative_drift=spread,
                    one_pixel_jump=jump,samples=rows)
        with out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
