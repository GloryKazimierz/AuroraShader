"""Solar glint under a cloud gap: prove an empty camera ray never implies an empty light ray.

A fixed analytic lake lies four metres below the camera. Draw the sky, sun tag,
indexed native grid and an isolated glass cover with the production programs.
Use a common rasterized cloud layer for both shader trees. The two open rows
are fixed in world space. The water and terrain shadow inputs are controlled.
"""
import argparse
import json
import math
from pathlib import Path
import tempfile
from unittest.mock import patch

import validate_gpu_cloud_glints as glints

o,cell,T=glints.o,glints.cell,glints.T
chain,cover=glints.chain,glints.block
require=o.gpu.require
SEAL=(0.,0.,0.,-4096.)
EMPTY=(0.,0.,0.,0.)
SUN=(0.,math.sin(math.radians(14.)),-math.cos(math.radians(14.)))


def bind(shader_dir):
    o.cg.SHADERS=o.gpu.SHADERS=shader_dir.resolve()
    o.cg.expand.cache_clear()
    return o.gpu.shader_digest()


def add(a,b):
    return tuple(min(1.,x+y) for x,y in zip(a,b))


def run(r,old,shaders,plate=None):
    digest=bind(shaders)
    cam,_,z,crop=glints.optics.display_cameras(1280,720,14.)
    _,_,w,h=crop
    chain.OPTIONS['WATER_REFLECTED_CLOUDS']=2
    options=dict(chain.OPTIONS,CELESTIAL_GLOW=1,SHADOWS_ENABLED=True,WATER_CELESTIAL_GLINT=1)
    u=o.scene_uniforms(cam)
    view=lambda v:tuple(T.dot(row[:3],v) for row in cam.model[:3])
    sx,sy=cover.contains(cam,view(SUN),w,h)
    # A gap at the camera-to-sun intersection. Another gap abuts the peak
    # glint so the neighboring rays cross a fully occupied row of 12 m cells.
    origin_z=(cell.ALT+cam.eye[1])*SUN[2]/SUN[1]
    require(origin_z+24.<z<origin_z+36.,'Camera did not see the intended gap')
    def sky(program):
        tex=[('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')] if program.endswith('textured') else []
        col=r.render(program,r.pair(program,options),w,h,tex,u,extra_targets=((1,1,'RGBA8'),),
                     optional=[n for n,_,_ in tex+u],capture_all=True)
        return col,o.extract(r,1)
    background,sky_tag=sky('gbuffers_skybasic')
    _,sun_tag=sky('gbuffers_skytextured')
    def mesh(c,a,p,*args,**kw):
        return cell.grid(c,z,p.with_suffix('.quad.mesh'))
    with patch.object(cell,'occupied',lambda i,j:j not in (0,2)), patch.object(cell,'OZ',origin_z), \
            patch.object(cell,'OX',6.),patch.object(o,'cloud_sheet_mesh',mesh):
        rgb,raw,cloud_tag=chain.capture(r,cam,cell.ALT,1.,'grid')
    require(rgb[sy][sx][3]<=0.,'Camera-to-sun ray was not in the sky aperture')
    # The harness clears untouched floating attachments to a negative sentinel.
    # Bare-sky cloud records in the real frame instead start empty.
    for y in range(h):
        for x in range(w):
            if rgb[y][x][3]<=0.:
                raw[y][x]=EMPTY
                rgb[y][x]=EMPTY
    # Reproduce the declared additive sky + one celestial layer at the seed;
    # clouds overwrite RGB and add alpha, glass adds all four tag channels.
    tags=[[cloud_tag[y][x] if rgb[y][x][3]>0. else sky_tag[y][x] for x in range(w)] for y in range(h)]
    tags[sy][sx]=add(tags[sy][sx],sun_tag[sy][sx])
    require(tuple(round(c*255) for c in tags[sy][sx])==(80,1,1,0),'Missing actual sky/sun evidence')
    depth=chain.constant((1.,0.,0.,1.))
    old_digest=bind(old)
    old_record,old_owner=chain.certify(r,cam,rgb,raw,cloud_tag)
    require(old_record[sy][sx]==EMPTY,'The baseline did not start empty')
    data,wet=o.water_scene(cam,background,rgb,depth,old_owner,True,False)
    for name,f in (('shadowProjection',.001),('shadowModelView',1.)):
        data['uniforms'].append((name,'m4',tuple((1. if i==15 else f) if i%5==0 else 0. for i in range(16))))
    data['textures']['shadowtex1']=[[(1.,0.,0.,1.)]*8 for _ in range(8)]

    # World oracle: intersect the actual view ray with water, then continue
    # from that point toward the fixed directional light up to y=128 m.
    # No screen-neighbor test or shader ownership information enters this truth.
    truth={}
    for y in range(h):
        for x in range(w):
            if not wet[y][x]:continue
            point=cell.at(cam,cam.ray(x,y),0.)
            hit=T.add(point,T.scale(SUN,cell.ALT/SUN[1]))
            row=math.floor((hit[2]-origin_z)/12.)
            on_grid=(6.-17*12.<=hit[0]<6.+18*12. and
                     math.floor((z-232.-origin_z)/12.)<=row<math.ceil((z+232.-origin_z)/12.))
            covered=on_grid and not (origin_z<=hit[2]<origin_z+12. or origin_z+24.<=hit[2]<origin_z+36.)
            truth[(x,y)]=(covered,hit)

    frames=[]
    def measure(name,record,owners,positive=False,block_targets=False):
        for y in range(h):
            for x in range(w):
                if wet[y][x]:continue
                data['textures']['colortex7'][y][x]=record[y][x]
                data['textures']['colortex8'][y][x]=owners[y][x]
        color,base,direct=glints.observe(r,data,options)
        if plate and (name=='old' or positive):
            frames.append((color,direct))
        if positive:
            control=o.render_resolve(r,data,options)
            drift=max(abs(a-b) for r1,r2 in zip(color,control) for p,q in zip(r1,r2) for a,b in zip(p,q))
            require(drift<2.e-5,('Readback changed the production pass',drift))
        total=hits=wrong=clear=solid=unseen=open_center=0
        misses={}
        in_rgb=[0.,0.];out_rgb=[0.,0.];max_error=0.
        for (x,y),(covered,hit) in truth.items():
            src=direct[y][x]
            if max(src[:3])<=1.e-4:continue
            total+=1
            require(base[y][x][3]==1. and color[y][x][3]==data['textures']['colortex0'][y][x][3],'Water ownership changed')
            if covered:solid+=1
            else:clear+=1
            if src[3]>.001:
                hits+=1
                wrong+=int(not covered)
                tx,ty=cover.contains(cam,view(T.sub(hit,cam.eye)),w,h)
                require(0<=tx<w and 0<=ty<h,'Projected target offscreen')
                if record[ty][tx]==SEAL:
                    open_center+=1
                    # A clear pixel center provides no cloud color. Verify the
                    # final depth and require observed geometry within one pixel.
                    require(data['textures']['depthtex0'][ty][tx][0]==1. and owners[ty][tx]==EMPTY,
                            'A covered target received a shadow')
                    unseen+=int(not any(record[j][i][2]<-1. for j in range(max(ty-1,0),min(ty+2,h))
                                        for i in range(max(tx-1,0),min(tx+2,w))))
                else:
                    unseen+=int(record[ty][tx][2]>=-1.)
            elif covered and positive:
                # Independent of the rasterizer and the shader's inward guard.
                # Separate a true opening from a seam between two occupied cells.
                gap_distance=min(abs(hit[2]-origin_z-j*12.) for j in (0,1,2,3))
                cell_distance=min(abs(math.remainder(hit[0]-6.,12.)),abs(math.remainder(hit[2]-origin_z,12.)))
                misses.setdefault(y,[]).append((gap_distance,cell_distance,sum(src[:3])))
            expected=0. if src[3]>.5 else 1.
            for channel in range(3):
                actual=color[y][x][channel]-base[y][x][channel]
                in_rgb[int(covered)]+=src[channel]
                out_rgb[int(covered)]+=actual
                max_error=max(max_error,abs(actual-expected*src[channel]))
        ratios=[b/a for b,a in zip(out_rgb,in_rgb)]
        result=dict(name=name,lit=total,real_cloud=solid,real_gap=clear,shadowed=hits,
                    false_shadows=wrong,unobserved_targets=unseen,clear_center=open_center,source_rgb=in_rgb,
                    gap_retained=ratios[0],cloud_retained=ratios[1],max_error=max_error)
        print(json.dumps(result),flush=True)
        require(solid>500 and clear>500 and min(in_rgb)>1.,'Expected energy on both sides of the aperture')
        require(wrong==0 and unseen==0 and max_error<2.e-5 and abs(ratios[0]-1.)<1.e-5,(name,'False glint shadow'))
        if positive:
            require(hits>500 and ratios[1]<.9 and open_center>100,'No useful recovery')
            require(sum(map(len,misses.values()))+hits==solid,'Incomplete residual analysis')
            result['residual_rows']=[
                dict(y_from_bottom=y, rays=len(group), distance_to_opening_m=min(t[0] for t in group),
                     closest_cell_edge_m=min(t[1] for t in group), glint_rgb_sum=sum(t[2] for t in group))
                for y,group in sorted(misses.items())]
        elif block_targets:
            require(open_center==0 and hits>500,'Late depth must reject clear targets only')
        else:
            require(hits==0 and abs(ratios[1]-1.)<1.e-5,(name,'Unsupported shadow'))
        return result

    rows=[measure('old',old_record,old_owner)]
    require(bind(shaders)==digest,'Candidate changed')
    carry,owner=chain.certify(r,cam,rgb,raw,tags)
    require(carry[sy][sx]==SEAL,'Expected a certified empty camera direction')
    require(all(carry[y][x]==old_record[y][x] for y in range(h) for x in range(w) if rgb[y][x][3]>0.),
            'Actual native cloud records changed')
    rows.append(measure('certified',carry,owner,True))
    with patch.object(o,'cloud_sheet_mesh',lambda c,a,p,*args,**kw:cover.glass_mesh(c,[(sx,sy)],p)):
        glass,_,glass_tag=o.cloud_draw(r,cam,128.,.65,'glass',glass=True,neutral=True)
    glass_surface=o.extract(r,1)
    require({(x,y) for y in range(h) for x in range(w) if glass[y][x][3]>0.}=={(sx,sy)},'Wrong glass footprint')
    tags[sy][sx]=add(tags[sy][sx],glass_tag[sy][sx])
    raw[sy][sx]=glass_surface[sy][sx]
    blocked,reset=chain.certify(r,cam,rgb,raw,tags)
    require(blocked[sy][sx]==EMPTY,'Early glass left a clear seed')
    rows.append(measure('early glass',blocked,reset))
    late=[list(row) for row in owner]
    late[sy][sx]=glass_tag[sy][sx]
    require(late[sy][sx]!=EMPTY,'Missing late glass ownership')
    rows.append(measure('late cover',carry,late))
    # Ownership can be cleared by a later opaque object over empty sky.
    depth0=data['textures']['depthtex0']
    require(depth0[sy][sx][0]==1.,'Expected an unobstructed camera ray')
    depth0[sy][sx]=(.4,0.,0.,1.)
    rows.append(measure('late depth',carry,owner))
    depth0[sy][sx]=(1.,0.,0.,1.)
    # Hold the direction to the sun open. Cover the other sky pixel
    # centers with depth-writing foreground and isolate the edge contribution.
    sites={(x,y) for y in range(h) for x in range(w)
           if carry[y][x]==SEAL and not wet[y][x] and (x,y)!=(sx,sy)}
    for x,y in sites:depth0[y][x]=(.4,0.,0.,1.)
    only_cloud=measure('late target depth',carry,owner,block_targets=True)
    require(only_cloud['shadowed']+rows[1]['clear_center']==rows[1]['shadowed'],
            'Late target depth changed the observed cloud population')
    rows.append(only_cloud)
    for x,y in sites:depth0[y][x]=(1.,0.,0.,1.)
    missing=[list(row) for row in carry]
    radius=round(.004*abs(cam.proj[1][1])*h)
    require(any(carry[sy+d][sx][2]<-1. for d in (radius,-radius)),'No evidence to remove')
    for d in (radius,-radius):missing[sy+d][sx]=EMPTY
    rows.append(measure('no supporting height',missing,owner))
    require(all(abs(a/b-1.)<1.e-5 for row in rows for a,b in zip(row['source_rgb'],rows[0]['source_rgb'])),
            'Unoccluded energy changed across controls')
    require(o.gpu.shader_digest()==digest,'Candidate changed during validation')
    if plate:
        # Compare the same two optical crops through one actual final pass.
        ys=[y for y in range(h) if any(wet[y])]
        lines=[frames[0][0][y]+frames[1][0][y] for y in ys]
        view=o.display(r,lines,options)
        board=[[(13,25,36)]*(3*w+16) for _ in range(len(ys)+19)]
        for j,label in enumerate(('BEFORE','AFTER','LIGHT PATH')):
            o.draw_text(board,4+j*(w+4),4,label)
        for i,y in enumerate(reversed(ys)):
            row=board[i+15]
            row[4:w+4]=view[i][:w]
            row[w+8:2*w+8]=view[i][w:]
            for x,src in enumerate(frames[1][1][y]):
                if (x,y) not in truth or max(src[:3])<=1.e-4:continue
                if not truth[x,y][0]: shade=(255,192,93)
                elif src[3]>.001: shade=(55,151,161)
                else: shade=(246,105,131)
                row[2*w+12+x]=shade
        o.png(plate,board)
    return dict(ok=True,shader_sha256=digest,baseline_sha256=old_digest,driver=r.gl,
                scope=__doc__,display=[1280,720],crop=crop,origin_z=origin_z,seed=[sx,sy],cases=rows)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,help='Optional previous shaders directory. Defaults to e027ba3 from local Git.')
    ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--plate',type=Path,help='Optional matched lake crops and ray map')
    args=ap.parse_args();out=args.report.resolve()
    if args.plate:
        require(not args.plate.exists() and args.plate.resolve()!=out,'Supply a new plate path')
    require(not out.exists(),'Supply a new report path')
    glints.FORMATS['shadowtex1']='R32F'
    with tempfile.TemporaryDirectory(prefix='sun-gap-',dir=out.parent) as tmp:
        driver=glints.quad.make_runner(Path(tmp))
        baseline=args.baseline
        if baseline is None:
            _,root=o.archived_tree(Path(tmp),'e027ba306173f388b7aa7049a88aa623cc1c83c2')
            baseline=root/'shaders'
        result=run(driver,baseline,args.shaders,args.plate)
        with out.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
