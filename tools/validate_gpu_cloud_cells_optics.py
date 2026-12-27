"""Render real 12 m cloud cells, their delayed observation and a grazing lake on the driver."""
import argparse
import copy
from contextlib import nullcontext
import json
import math
from pathlib import Path
import tempfile

import validate_cloud_cell_resolution as cell
import validate_cloud_water_observation as o
import validate_gpu_cloud_reflection as chain
import validate_gpu_cloud_quad as quad
from render_water_bench import png, draw_text


def display_cameras(w,h,angle):
    o.W,o.H=w,h;o.terrain.W,o.terrain.H=w,h
    c=o.cam(4.);v=o.cam(4.,True)
    z=-(cell.ALT-c.eye[1])/math.tan(math.radians(angle))
    center=(0.,cell.ALT,z)
    _,sky=cell.project(c,center,w,h);_,virtual=cell.project(v,center,w,h)
    lake=h-virtual
    # Avoid the horizontal viewport boundary and include both observed cloud
    # and receiver. A crop changes the NDC origin without changing pixel sizes.
    width=136;left=(w-width)//2
    bot=max(0,math.floor(lake-36));top=min(h,math.ceil(sky+42))
    height=top-bot
    def crop_camera(base,bottom):
        result=copy.copy(base);result.proj=[list(row) for row in base.proj]
        for k in range(4):
            result.proj[0][k]=w/width*base.proj[0][k]+((w-2*left)/width-1)*base.proj[3][k]
            result.proj[1][k]=h/height*base.proj[1][k]+((h-2*bottom)/height-1)*base.proj[3][k]
        result.ray=lambda x,y:cell.direction(base,x+left,y+bottom,w,h)
        return result
    cam,mirror=crop_camera(c,bot),crop_camera(v,h-bot-height)
    o.W,o.H=width,height;o.terrain.W,o.terrain.H=width,height
    return cam,mirror,z,(left,bot,width,height)


def reference_confidence(cam, x, y, cloud_view, width, height):
    """Project the analytic flat mirror ray and the measured 3D hit independently.

    The height comes from the cloud record (including portable depth error).
    Neither opacity nor the rendered water color participates in this estimate.
    """
    ray=cam.ray(x,y)
    world=(ray[0],-ray[1],ray[2])
    seed=tuple(o.terrain.dot(world,row[:3]) for row in cam.model[:3])
    def margin(v):
        clip=[sum(w*a for w,a in zip(row,(*v,1.))) for row in cam.proj]
        return min((1.-abs(clip[i]/clip[3]))*length*.5 for i,length in enumerate((width,height)))
    border=min(margin(seed),margin(cloud_view))
    radius=max(4.,min(.035*cam.focal,96.,min(width,height)/8.))
    t=max(0.,min(1.,(border-.5)/radius))
    return t*t*(3.-2.*t)


def one_case(r,w,h,angle,alpha=1.):
    cam,mirror,z,crop=display_cameras(w,h,angle)
    left,bot,width,height=crop
    o.cloud_sheet_mesh=lambda c,a,p,*args,**kw:cell.grid(c,z,p.with_suffix('.quad.mesh'))
    upper_sky=o.sky(r,cam,1);mirror_sky=o.sky(r,mirror,1)
    limited,_,_=o.cloud_draw(r,mirror,cell.ALT,alpha,'mirror-camera-frustum')
    # A water-to-cloud ray may observe a panel seen by the real camera even
    # when it lies beyond the mirrored camera's display clipping plane.
    # Extend only oracle far Z, preserving sample centers and projection XY.
    world_mirror=copy.copy(mirror)
    world_mirror.proj=[list(row) for row in mirror.proj]
    near,far=.1,4096.
    world_mirror.proj[2][2]=-(far+near)/(far-near)
    world_mirror.proj[2][3]=-2.*far*near/(far-near)
    truth,_,_=o.cloud_draw(r,world_mirror,cell.ALT,alpha,'world-mirror-oracle')
    visible,depth,base_owner=o.cloud_draw(r,cam,cell.ALT,alpha,'camera-grid-oracle')
    scores={};maps={}
    paths=('off','screen','full_pixel_reference','native')
    for index,path in enumerate(paths):
        mode=min(index,2)
        r.full_pixel_reference=(path=='full_pixel_reference')
        chain.OPTIONS['WATER_REFLECTED_CLOUDS']=mode
        options=dict(chain.OPTIONS,CELESTIAL_GLOW=1)
        if mode==0:
            data,wet=o.water_scene(cam,upper_sky,visible,depth,base_owner,True,True)
            off=o.render_resolve(r,data,options)
            continue
        actual,raw,early=chain.capture(r,cam,cell.ALT,alpha,'real-grid-'+str(mode))
        record,empty=chain.certify(r,cam,actual,raw,early)
        fifth=o.extract(r,1)
        data,wet=o.water_scene(cam,upper_sky,visible,depth,empty,True,True)
        for y in range(height):
            for x in range(width):
                if not wet[y][x]:
                    data['textures']['colortex7'][y][x]=record[y][x]
                    data['textures']['colortex5'][y][x]=fifth[y][x]
        encoded=sum(p[2]<-1. and p[1]>=2. for row in record for p in row)
        o.gpu.require((encoded>0)==(mode==2),('Unexpected packed cloud records',path,encoded))
        on,probe=chain.draw_probe(r,data,options)
        hits=wrong=changed=clipped=0;max_error=0.;map_image=[];examples=[]
        feathered=0
        max_weight_error=0.
        for y in range(height):
            stripe=[]
            for x in range(width):
                accepted=probe[y][x][3]>0.
                q=truth[height-1-y][x]
                if accepted:
                    hits+=1
                    support=reference_confidence(cam,x,y,probe[y][x][:3],width,height)
                    observed_byte=math.floor(alpha*255.+.5)/255.
                    opacity=observed_byte*support
                    weight_error=abs(probe[y][x][3]-opacity)
                    max_weight_error=max(max_weight_error,weight_error)
                    if support<1.:
                        feathered+=1
                    elif weight_error>6e-8:
                        raise RuntimeError(('Interior opacity changed',path,x,y,weight_error))
                    if q[3]>0. and limited[height-1-y][x][3]<=0.:clipped+=1
                    if q[3]<=0.:
                        wrong+=1
                        if len(examples)<8:
                            loc=cell.at(mirror,mirror.ray(x,height-1-y),cell.ALT)
                            ref=probe[y][x]
                            qworld=o.terrain.add(cam.eye,o.terrain.add(o.terrain.scale(cam.right,ref[0]),o.terrain.add(o.terrain.scale(cam.up,ref[1]),o.terrain.scale(cam.forward,-ref[2]))))
                            examples.append((x+left,y+bot,loc,qworld,cell.indices(loc),cell.occupied(*cell.indices(loc))))

                    else:
                        weight=o.flat_mirror_share(cam,x,y)
                        for k in range(3):
                            expect=off[y][x][k]+weight*opacity*(q[k]-mirror_sky[height-1-y][x][k])
                            max_error=max(max_error,abs(on[y][x][k]-expect))
                    changed+=on[y][x]!=off[y][x]
                else:o.gpu.require(on[y][x]==off[y][x],(mode,y,x,'No cloud evidence but water changed'))
                o.gpu.require(on[y][x][3]==off[y][x][3],(mode,'Water alpha'))
                stripe.append((248,76,62) if accepted and q[3]<=0. else (73,189,166) if accepted
                              else (68,81,94) if wet[y][x] and q[3]>0. else (20,27,34))
            map_image.append(stripe)
        o.gpu.require(hits>50 and changed==hits and max_error<8e-5,(mode,hits,changed,max_error))
        o.gpu.require(0<feathered<hits and max_weight_error<8e-5,
                      (path,'Screen edge confidence',feathered,hits,max_weight_error))
        if mode>=2 and wrong: print('FALSE SAMPLES',mode,examples,flush=True)
        if mode>=2:o.gpu.require(wrong==0,(mode,'Mirrored clear sky gained cloud',wrong))
        negative={}
        if path=='native':
            native=o.render_resolve(r,data,options)
            o.gpu.require(native==on,'Observation MRT changed production color')
            for name,tag in [('glass',(1.,0.,0.,0.)),('water',(1/255.,0.,1.,0.))]:
                alternate={**data,'textures':dict(data['textures'])}
                alternate['textures']['colortex8']=[[tag if not wet[y][x] and record[y][x][2]<-1. else pixel
                                                   for x,pixel in enumerate(row)] for y,row in enumerate(data['textures']['colortex8'])]
                o.gpu.require(o.render_resolve(r,alternate,options)==off,(name,'Late blocker changed output'))
                negative[name]=width*height
        scores[path]=dict(accepted=hits,feathered=feathered,max_opacity_error=max_weight_error,packed_cell_sources=encoded,false_cloud=wrong,visible_beyond_display_mirror_far=clipped,changed=changed,max_mirror_rgb_error=max_error,
                               late_owner_same_rgba=negative)
        # Present only the receiver span, at its native pixel spacing.
        rows=[y for y in range(height) if any(col in ((248,76,62),(73,189,166)) for col in map_image[y])]
        maps[path]=(map_image,min(rows),max(rows))
        print('native',w,h,angle,mode,scores[path],flush=True)
    o.gpu.require(scores['native']['accepted']>scores['full_pixel_reference']['accepted'], 'Measured-cell mode failed to recover source')
    o.gpu.require(r.reference_bypasses>0,'Full-pixel reference was never compiled')
    y0=max(0,min(a[1] for a in maps.values())-2);y1=min(height,max(a[2] for a in maps.values())+3)
    strips=[list(reversed(maps[k][0][y0:y1])) for k in paths[1:]]
    return dict(display=[w,h],pixel_crop=list(crop),elevation_deg=angle,cloud_source_alpha=alpha,reference_bypasses=r.reference_bypasses,center_distance_m=-z,results=scores),strips


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',type=Path,required=True);ap.add_argument('--plate',type=Path,required=True)
    ap.add_argument('--angle',default=8.,type=float)
    ap.add_argument('--height',default=720,type=int,choices=(720,1080))
    ap.add_argument('--alpha',default=1.,type=float)
    ap.add_argument('--keep',action='store_true',help='Retain native manifests and raw textures for controlled timing')
    a=ap.parse_args();out,plate=a.report.resolve(),a.plate.resolve()
    o.gpu.require(not out.exists() and not plate.exists(),'Use new output paths')
    o.cg.SHADERS=o.gpu.SHADERS=a.shaders.resolve();o.cg.expand.cache_clear()
    with (tempfile.TemporaryDirectory(dir=out.parent,prefix='cloud-cell-chain-') if not a.keep else nullcontext(tempfile.mkdtemp(dir=out.parent,prefix='saved-cloud-cell-'))) as tmp:
        print('Native scratch',tmp,flush=True)
        r=quad.make_runner(Path(tmp));row,images=one_case(r,a.height*16//9,a.height,a.angle,a.alpha)
        iw=len(images[0][0]);ih=len(images[0])
        board=[[(14,21,29)]*(iw*3) for _ in range(ih+14)]
        for i,(label,img) in enumerate(zip(('SAMPLE CENTERS','FULL PIXEL','MEASURED CELL'),images)):
            draw_text(board,i*iw+2,2,label)
            for y,stripe in enumerate(img):board[y+13][i*iw:(i+1)*iw]=stripe
        png(plate,board)
        report=dict(ok=True,shader_sha256=o.gpu.shader_digest(),driver=r.gl,case=row,
                    reference='The checked-out native shader with only cloudObservedCell disabled in composite1. Its cloud producer, measured plane, four source samples and geometric margins remain identical.',
                    scope='Actual native indexed cloud cells, three production passes and independent mirrored native geometry. Off-axis crop preserves display pixel spacing. Planar water G-buffer is analytic. Teal marks a correctly reflected visible cloud, red a mirror false positive; gray a real mirrored cloud for which the shader retained sky.')
        with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)
if __name__=='__main__':main()
