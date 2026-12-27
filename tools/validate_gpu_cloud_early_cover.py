"""Exercise early foreground on only the containing cloud-source pixels of genuine water rays."""
import argparse
import json
import math
from pathlib import Path
import tempfile

import validate_cloud_water_observation as o
import validate_gpu_cloud_reflection as chain
import validate_gpu_cloud_quad as quad
import validate_gpu_cloud_cells_optics as optics
import validate_cloud_cell_resolution as cell


def contains(cam,x,w,h):
    sx=(cam.proj[0][0]*x[0]+cam.proj[0][2]*x[2])/(-x[2])
    sy=(cam.proj[1][1]*x[1]+cam.proj[1][2]*x[2])/(-x[2])
    return int(math.floor((.5*sx+.5)*w)),int(math.floor((.5*sy+.5)*h))


def glass_mesh(cam,pixels,path):
    lines=[n+' '+' '.join(map(str,o.matrix_uniform(m))) for n,m in (('projection',cam.proj),('modelview',cam.model))]
    for x,y in pixels:
        for dx,dy in ((-.44,-.44),(.44,-.44),(.44,.44),(-.44,-.44),(.44,.44),(-.44,.44)):
            rel=o.terrain.scale(cam.ray(x+dx,y+dy),60.)
            lines.append('vertex '+' '.join(map(str,(*rel,0.,0.,1.,.5,.5,0.,1.,0.,0.,0.,0.,0.,0.))))
    path.write_text('\n'.join(lines)+'\n',encoding='ascii');return path


def run(r,mode):
    c,v,z,crop=optics.display_cameras(1280,720,8.);_,_,w,h=crop
    o.cloud_sheet_mesh=lambda cc,a,p,*args,**kw:cell.grid(cc,z,p.with_suffix('.quad.mesh'))
    chain.OPTIONS['WATER_REFLECTED_CLOUDS']=mode;options=dict(chain.OPTIONS,CELESTIAL_GLOW=1)
    sky=o.sky(r,c,1)
    direct,depth,_=o.cloud_draw(r,c,cell.ALT,1.,'direct-source')
    display,raw,tags=chain.capture(r,c,cell.ALT,1.,'early-cloud')

    def optics_pass(first,owners):
        carried,reset=chain.certify(r,c,display,first,owners)
        scratch=o.extract(r,1)
        data,wet=o.water_scene(c,sky,direct,depth,reset,True,True)
        for y in range(h):
            for x in range(w):
                if not wet[y][x]:
                    data['textures']['colortex7'][y][x]=carried[y][x]
                    data['textures']['colortex5'][y][x]=scratch[y][x]
        return chain.draw_probe(r,data,options),carried
    (before,probe),carried=optics_pass(raw,tags)
    receivers={}
    for y in range(h):
        for x in range(w):
            if probe[y][x][3]<=0.:continue
            q=contains(c,probe[y][x],w,h)
            if 0<=q[0]<w and 0<=q[1]<h and carried[q[1]][q[0]][2]<-1.:
                receivers.setdefault(q,[]).append((x,y))
    # Each chosen pixel is isolated; at least two of the four neighbours remain
    # unique, genuinely observed cloud samples. No glass covers the receiver.
    selected=[]
    for q in sorted(receivers,key=lambda q:(q[1],q[0])):
        if all(max(abs(q[0]-p[0]),abs(q[1]-p[1]))>=5 for p in selected):
            selected.append(q)
    o.gpu.require(len(selected)>=20,('Need independently blocked projection pixels',len(selected)))
    o.cloud_sheet_mesh=lambda cc,a,p,*args,**kw:glass_mesh(cc,selected,p)
    glass,_,glass_tags=o.cloud_draw(r,c,128.,.65,'glass-slivers',glass=True,neutral=True)
    glass_surface=o.extract(r,1)
    observed={(x,y) for y in range(h) for x in range(w) if glass[y][x][3]>0.}
    o.gpu.require(observed==set(selected),'Glass geometry did not cover exactly the selected source pixels')
    mixed=[list(row) for row in tags];surface=[list(row) for row in raw]
    for x,y in selected:
        mixed[y][x]=tuple(min(1.,a+b) for a,b in zip(tags[y][x],glass_tags[y][x]))
        surface[y][x]=glass_surface[y][x]
    (after,other),blocked=optics_pass(surface,mixed)
    o.gpu.require(all(blocked[y][x]==(0.,0.,0.,0.) for x,y in selected),'Deferred carried early glass')
    chosen=[p for q in selected for p in receivers[q]]
    escaped=sum(other[y][x][3]>0. for x,y in chosen)
    remaining=sum(p[3]>0. for row in other for p in row)
    original=sum(p[3]>0. for row in probe for p in row)
    o.gpu.require(remaining>500 and len(chosen)>20 and original>remaining,
                  (original,remaining,len(chosen)))
    return dict(before_cloud_hits=original,after_cloud_hits=remaining,isolated_early_glass_pixels=len(selected),
                tested_receiver_rays=len(chosen),receiver_rays_still_reading_through_early_glass=escaped,
                blocked_after_losing_early_source=len(chosen)-escaped,all_glass_rejected_at_deferred=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--mode',type=int,default=2);ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--expect-leak',action='store_true',help='Negative control on the initial cell implementation')
    a=ap.parse_args();out=a.report.resolve();o.gpu.require(not out.exists(),'Fresh output needed')
    o.cg.SHADERS=o.gpu.SHADERS=a.shaders.resolve();o.cg.expand.cache_clear()
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='early-cloud-cover-') as tmp:
        r=quad.make_runner(Path(tmp));data=run(r,a.mode)
        leak=data['receiver_rays_still_reading_through_early_glass']
        print(data,flush=True)
        o.gpu.require((leak>0) if a.expect_leak else (leak==0),'Unexpected early ownership behavior')
        data.update(shader_sha256=o.gpu.shader_digest(),driver=r.gl,mode=a.mode,
                    negative_control=a.expect_leak,scope='Native cloud rectangles and actual transparent non-water gbuffers_water geometry projected onto isolated single source texels. Known shaderpack blend factors applied to GPU fragment outputs before the real deferred pass; positive and blocked water reflections evaluated by production composite1.')
        with out.open('x',encoding='utf8') as f:json.dump(data,f,indent=2,allow_nan=False)
if __name__=='__main__':main()
