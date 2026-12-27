"""Measure actual 12 m native cloud cells at display pixel spacing using off-axis GPU crops."""
import argparse
import copy
import json
import math
from pathlib import Path
import tempfile

import validate_gpu_cloud_quad as quad
import validate_gpu_cloud_reflection as chain
import validate_cloud_water_observation as o

WIDTH,HEIGHT=160,88
ALT=128.
CELL=12.
OX,OZ=1.73,-2.4
T=o.terrain


def occupied(i,j):
    # Keep holes at several world positions, independent of the camera.
    return (i+2*j)%8 not in (0,1)


def indices(p):
    return math.floor((p[0]-OX)/CELL),math.floor((p[2]-OZ)/CELL)


def grid(c,center_z,mesh):
    lines=[n+' '+' '.join(map(str,o.matrix_uniform(m))) for n,m in (('projection',c.proj),('modelview',c.model))]
    for i in range(-17,18):
        for j in range(math.floor((center_z-232-OZ)/CELL), math.ceil((center_z+232-OZ)/CELL)):
            if not occupied(i,j):continue
            x,z=i*CELL+OX,j*CELL+OZ
            corners=[(x,ALT,z),(x+CELL,ALT,z),(x+CELL,ALT,z+CELL),(x,ALT,z+CELL)]
            for k in (0,1,2,0,2,3):
                position=T.sub(corners[k],c.eye)
                lines.append('vertex '+' '.join(map(str,(*position,0.,-1.,0.,.5,.5,0.,1.,0.,0.,0.,0.,0.,0.))))
    mesh.write_text('\n'.join(lines)+'\n',encoding='ascii')
    return mesh


def direction(c,x,y,w,h):
    return T.add(c.forward,T.add(T.scale(c.right,(x+.5-w/2)/c.focal),T.scale(c.up,(y+.5-h/2)/c.focal)))


def project(c,p,w,h):
    q=T.sub(p,c.eye);z=T.dot(q,c.forward)
    return (w/2+c.focal*T.dot(q,c.right)/z,h/2+c.focal*T.dot(q,c.up)/z)


def at(c,ray,y):
    return T.add(c.eye,T.scale(ray,(y-c.eye[1])/ray[1]))


def run_bin(r,w,h,elevation):
    o.W,T.W=w,w;o.H,T.H=h,h
    c=o.cam(4.)
    z=-(ALT-c.eye[1])/math.tan(math.radians(elevation))
    mid=(0.,ALT,z)
    sx,sy=project(c,mid,w,h)
    left,bot=math.floor(sx-WIDTH/2),math.floor(sy-HEIGHT/2)
    crop=copy.copy(c)
    crop.proj=[list(row) for row in c.proj]
    for k in range(4):
        crop.proj[0][k]=(w/WIDTH)*c.proj[0][k]+((w-2*left)/WIDTH-1.)*c.proj[3][k]
        crop.proj[1][k]=(h/HEIGHT)*c.proj[1][k]+((h-2*bot)/HEIGHT-1.)*c.proj[3][k]
    o.W,T.W=WIDTH,WIDTH;o.H,T.H=HEIGHT,HEIGHT
    o.cloud_sheet_mesh=lambda camera,alt,path,*args,**kw:grid(camera,z,path.with_suffix('.quad.mesh'))
    chain.OPTIONS['WATER_REFLECTED_CLOUDS']=2
    rgb,raw,tag=chain.capture(r,crop,ALT,1.,'physical-'+str(h)+'-'+str(elevation))
    # The producer is tested against the authored geometry. The separate optics
    # test compares the actual composite against an independently drawn mirror.
    encoded=0
    max_plane_error=max_cell_error=0.
    source_count=full_count=0;exceptions=[]
    for y in range(HEIGHT):
        for x in range(WIDTH):
            gx,gy=x+left,y+bot
            if not (0<=gx<w and 0<=gy<h) or rgb[y][x][3]<=0. or raw[y][x][2]<65536.:continue
            ray=direction(c,gx,gy,w,h);truth=at(c,ray,ALT)
            i,j=indices(truth)
            plane_height=c.eye[1]-raw[y][x][3]
            max_plane_error=max(max_plane_error,abs(plane_height-ALT))
            code=tuple(round(255.*t) for t in tag[y][x][1:3])
            if code!=(0,0):
                o.gpu.require(all(1<=t<=254 for t in code),('Invalid source code',code))
                encoded+=1
                # The rasterizer can choose either face exactly at a shared edge.
                # Compare in the periodic cell frame, before shrinking the bounds.
                surface=at(c,ray,plane_height)
                for pos,origin,b in zip((surface[0],surface[2]),(OX,OZ),code):
                    displacement=pos-origin-(b-1)*CELL/253.
                    max_cell_error=max(max_cell_error,abs(math.remainder(displacement,CELL)))
            inside=raw[y][x][0]<=-1.
            if inside:
                for dx in (-.5,.5):
                    for dy in (-.5,.5):
                        pt=at(c,direction(c,gx+dx,gy+dy,w,h),ALT)
                        if indices(pt)!=(i,j):
                            lo_x,lo_z=OX+i*CELL,OZ+j*CELL
                            beyond=max(lo_x-pt[0],pt[0]-lo_x-CELL,lo_z-pt[2],pt[2]-lo_z-CELL)
                            exceptions.append(dict(source_pixel=[gx,gy],outside_m=beyond,
                                                   neighboring_cell_has_cloud=occupied(*indices(pt))))
            source_count+=1;full_count+=inside
    o.gpu.require(source_count>30 and encoded>0,('Missing native cells',w,elevation,source_count,encoded))
    ok=max_plane_error<.002 and max_cell_error<.045 and not exceptions
    print(w,h,elevation,source_count,full_count,encoded,max_plane_error,max_cell_error,flush=True)
    return dict(ok=ok,display=[w,h],crop=[WIDTH,HEIGHT],elevation_deg=elevation,center_distance_m=-z,
                actual_source=source_count,encoded_sources=encoded,full_pixel_source=full_count,
                corners_exceeding_authored_face=exceptions,
                plane_height_error_m=max_plane_error,max_axis_error_m=max_cell_error)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',type=Path,required=True);args=ap.parse_args();out=args.report.resolve()
    o.gpu.require(not out.exists(),'Use a fresh report')
    o.cg.SHADERS=o.gpu.SHADERS=args.shaders.resolve();o.cg.expand.cache_clear()
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='native-cloud-cell-') as tmp:
        r=quad.make_runner(Path(tmp))
        rows=[run_bin(r,w,h,a) for w,h in ((192,112),(1280,720),(1920,1080)) for a in (8.,14.,20.)]
        report=dict(ok=all(row['ok'] for row in rows),shader_sha256=o.gpu.shader_digest(),driver=r.gl,cases=rows,
                    cloud_cell_m=[12,4,12],cropped_display_gpu=True,
                    all_full_pixel_flags_exact=not any(row['corners_exceeding_authored_face'] for row in rows),
                    scope='Indexed native cloud GPU draws. Central 160x88 off-axis crops keep the specified display spacing. A CPU ray intersects each recorded plane and compares both packed local axes to the authored 12 m grid, modulo one cell. The full-pixel sign is checked against all four geometric corners. The separate optical fixtures test final mirror visibility.')
    with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)
    o.gpu.require(report['ok'],'GPU cell bounds exceeded. Inspect '+str(out))


if __name__=='__main__':main()
