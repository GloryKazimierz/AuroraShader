"""Single cropped flat lake. Keep the original angular evidence, then block each newly accepted direction."""
import tempfile,json
from pathlib import Path
import argparse

ap=argparse.ArgumentParser(description=__doc__)
ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
ap.add_argument('--plate',type=Path)
ap.add_argument('--report',type=Path,required=True)
ap.add_argument('--angle',type=int,choices=(8,14,20),default=14,
                help='Center the cloud deck crop at this elevation in degrees')
args=ap.parse_args()
from render_water_bench import png,draw_text
import validate_gpu_cloud_cells_optics as optics
import validate_gpu_cloud_early_cover as cover
import validate_cloud_cell_resolution as cell
import validate_gpu_cloud_reflection as chain
import validate_gpu_cloud_quad as quad
import validate_cloud_water_observation as o
T=cell.T
require=o.gpu.require
out=args.report.resolve()
require(not out.exists(),'Use new report path')
if args.plate:
    require(not args.plate.exists() and args.plate.resolve()!=out,'Use new comparison path')
o.cg.SHADERS=o.gpu.SHADERS=args.shaders.resolve()
o.cg.expand.cache_clear()
digest=o.gpu.shader_digest()
EMPTY=(0.,0.,0.,0.)
SEAL=(0.,0.,0.,-4096.)
def bytes4(p):return tuple(round(c*255) for c in p)
def add(p,q):return tuple(min(1.,a+b) for a,b in zip(p,q))
def test(r):
    cam,mirror,z,crop=optics.display_cameras(1280,720,args.angle)
    _,_,w,h=crop
    chain.OPTIONS['WATER_REFLECTED_CLOUDS']=2
    options=dict(chain.OPTIONS,CELESTIAL_GLOW=1)
    u=o.scene_uniforms(cam)
    def sky(program):
        tex=[('gtexture',[[(1.,1.,1.,1.)]],'RGBA32F')] if program.endswith('textured') else []
        col=r.render(program,r.pair(program,options),w,h,tex,u,extra_targets=((1,1,'RGBA8'),),
                     optional=[n for n,_,_ in tex+u],capture_all=True)
        return col,o.extract(r,1)
    print('sky and celestial tags',flush=True)
    background,sky_tag=sky('gbuffers_skybasic')
    _,sun_tag=sky('gbuffers_skytextured')
    require(all(bytes4(p)==(64,1,0,0) for row in sky_tag for p in row),'Wrong background code')
    require(all(bytes4(p)==(16,0,1,0) for row in sun_tag for p in row),'Wrong celestial code')
    o.cloud_sheet_mesh=lambda c,a,p,*args,**kw:cell.grid(c,z,p.with_suffix('.quad.mesh'))
    print('indexed grid',flush=True)
    rgb,raw,tag=chain.capture(r,cam,cell.ALT,1.,'indexed-grid')
    # Reproduce declared additive sky blending and cloud RGB overwrite, alpha add.
    sky_layers=[[add(sky_tag[y][x],sun_tag[y][x]) if x%2 else sky_tag[y][x] for x in range(w)] for y in range(h)]
    # The native harness clears untouched target channels to a negative sentinel.
    # Match the in-game attachment clear before doing the declared blend.
    for y in range(h):
        for x in range(w):
            if rgb[y][x][3]<=0.:
                rgb[y][x]=raw[y][x]=EMPTY
    tags=[[tag[y][x] if rgb[y][x][3]>0. else sky_layers[y][x] for x in range(w)] for y in range(h)]
    depth=chain.constant((1.,0.,0.,1.))
    print('positive deferred',flush=True)
    record,owner=chain.certify(r,cam,rgb,raw,tags)
    invalid=sum((record[y][x]==SEAL)!=(rgb[y][x][3]<=0.) for y in range(h) for x in range(w))
    require(invalid==0,('Early sky marker mismatch',invalid))
    data,wet=o.water_scene(cam,background,rgb,depth,owner,True,False)
    def install(field,late):
        for y in range(h):
            for x in range(w):
                if not wet[y][x]:
                    data['textures']['colortex7'][y][x]=field[y][x]
                    data['textures']['colortex8'][y][x]=late[y][x]
    install(record,owner)
    print('positive resolved',flush=True)
    on,probe=chain.draw_probe(r,data,options)
    require(on==o.render_resolve(r,data,options),'Diagnostic attachment changed the water')
    # With the one extra marker cleared, the ordinary path remains intact.
    install([[EMPTY if v==SEAL else v for v in row] for row in record],owner)
    off=o.render_resolve(r,data,options)
    candidates={};wrong=regular=changes=0
    recovered_points=set()
    height_seeds=set()
    open_targets=set()
    target_only=0
    ordinary=set()
    for y in range(h):
        for x in range(w):
            if probe[y][x][3]<=0.:
                require(on[y][x]==off[y][x],'Unobserved color changed')
                continue
            ray=cam.ray(x,y)
            view=tuple(T.dot((ray[0],-ray[1],ray[2]),row[:3]) for row in cam.model[:3])
            sx,sy=cover.contains(cam,view,w,h)
            qx,qy=cover.contains(cam,probe[y][x],w,h)
            clear_seed=record[sy][sx]==SEAL
            clear_target=record[qy][qx]==SEAL
            if not clear_seed and not clear_target:
                regular+=1
                ordinary.add((x,y))
                require(on[y][x]==off[y][x],'Primary cloud color changed')
                continue
            if clear_seed:
                height_seeds.add((sx,sy))
            else:
                target_only+=1
            if clear_target:open_targets.add((x,y))
            site=(sx,sy) if clear_seed else (qx,qy)
            require(rgb[site[1]][site[0]][3]<=0.,'Primary cloud reused as a clear direction')
            target=cell.at(mirror,mirror.ray(x,h-1-y),cell.ALT)
            if not cell.occupied(*cell.indices(target)):wrong+=1
            require(record[qy][qx][2]<-1. or clear_target,'Missing target evidence')
            recovered_points.add((x,y))
            changes+=on[y][x]!=off[y][x]
            candidates.setdefault(site,[]).append((x,y))
    print('regular, recovered, wrong',regular,changes,wrong,len(candidates),flush=True)
    require(len(candidates)>40 and changes>40 and regular>100 and wrong==0,'Need real evidence')
    # Change only one of two measurements, well away from the target.
    # Never alter the other measurement used by any selected test ray.
    radius=round(.004*abs(cam.proj[1][1])*h)
    changed_heights=[list(row) for row in record]
    tested=[];protected=set();edits=set()
    def measured(x,y):
        if not 0<=y<h:return False
        v=record[y][x]
        return v[2]<-1. and v[1]>=2. and (v[0]>=2. or v[0]<=-3.)
    for (sx,sy),receivers in candidates.items():
        if (sx,sy) not in height_seeds:continue
        if not all(measured(sx,sy+j) for j in (-radius,radius)):continue
        # A clear pixel may also be the projected target of another ray.
        # Perturb only single-receiver directions to keep controls independent.
        if len(receivers)!=1:continue
        rx,ry=receivers[0]
        tx,ty=cover.contains(cam,probe[ry][rx],w,h)
        edit=(sx,sy+radius)
        keep={(sx,sy-radius)}|{(tx+i,ty+j) for i in (-1,0,1) for j in (-1,0,1)}
        if edit in keep or edit in protected or keep & edits:continue
        edits.add(edit);protected.update(keep)
        old=record[sy+radius][sx]
        changed_heights[sy+radius][sx]=(*old[:3],old[3]-.025)
        tested.extend(receivers)
    require(len(tested)>20,('Too few conflicting height observations',len(tested)))
    install(changed_heights,owner)
    conflict,observed=chain.draw_probe(r,data,options)
    for x,y in tested:
        require(observed[y][x][3]==0. and conflict[y][x]==off[y][x],'World heights disagreed')

    # A late opaque draw may reset ownership to zero over an empty scene.
    # Keep the deferred tag, change only the final depth at the clear site.
    install(record,owner)
    final_depth=data['textures']['depthtex0']
    for sx,sy in candidates:
        require(final_depth[sy][sx][0]==1.,'Expected final sky depth')
        final_depth[sy][sx]=(.4,0.,0.,1.)
    covered,obs=chain.draw_probe(r,data,options)
    leaks=sum(obs[y][x][3]>0. or covered[y][x]!=off[y][x] for x,y in recovered_points)
    print('Final depth escapes',leaks,'of',len(recovered_points),flush=True)
    require(leaks==0,'A late opaque draw left a usable sky marker')
    for sx,sy in candidates:
        final_depth[sy][sx]=(1.,0.,0.,1.)

    kinds=['glass','late','missing','terrain','depth','second_depth','celestial_only',
           'duplicate_sky','double_overlay','cloud_no_record']
    groups={k:[] for k in kinds}
    for i,p in enumerate(sorted(candidates)):groups[kinds[i%len(kinds)]].append(p)
    print('early glass',flush=True)
    o.cloud_sheet_mesh=lambda c,a,p,*args,**kw:cover.glass_mesh(c,groups['glass'],p)
    glass,_,glass_tag=o.cloud_draw(r,cam,128.,.65,'early-glass',glass=True,neutral=True)
    gs=o.extract(r,1)
    require({(x,y) for y in range(h) for x in range(w) if glass[y][x][3]>0.}==set(groups['glass']),'Glass footprint')
    surf=chain.constant((.5,1.,.5,0.))
    near=chain.constant((1.,0.,0.,1.))
    second=chain.constant((1.,0.,0.,1.))
    for k,sites in groups.items():
        for x,y in sites:
            if k=='glass':tags[y][x]=add(tags[y][x],glass_tag[y][x]);raw[y][x]=gs[y][x]
            if k=='missing':tags[y][x]=EMPTY
            if k=='terrain':surf[y][x]=(.5,1.,.5,1.)
            if k=='depth':near[y][x]=(.45,0.,0.,1.)
            if k=='second_depth':second[y][x]=(.8,0.,0.,1.)
            if k=='double_overlay':tags[y][x]=add(sky_tag[y][x],add(sun_tag[y][x],sun_tag[y][x]))
            if k=='celestial_only':tags[y][x]=sun_tag[y][x]
            if k=='duplicate_sky':tags[y][x]=add(sky_tag[y][x],sky_tag[y][x])
            if k=='cloud_no_record':tags[y][x]=(128/255.,0.,0.,1/255.)
    print('negative deferred',flush=True)
    tex=[('colortex0',rgb,'RGBA32F'),('colortex1',surf,'RGBA16'),('colortex2',chain.constant(EMPTY),'RGBA16'),
         ('colortex7',raw,'RGBA32F'),('colortex8',tags,'RGBA8'),('depthtex1',near,'R32F'),('depthtex2',second,'R32F')]
    r.render('negative deferred',r.pair('deferred',options),w,h,tex,u,
             extra_targets=((1,1,'RGBA16F'),(2,2,'R32F'),(3,3,'RGBA32F'),(4,4,'RGBA8'),(5,5,'R16F')),
             optional=[n for n,_,_ in tex+u],capture_all=True)
    blocked,late=o.extract(r,3),o.extract(r,4)
    for k,sites in groups.items():
        for x,y in sites:
            require(blocked[y][x]==(SEAL if k=='late' else EMPTY),('Unexpected carry',k,x,y,blocked[y][x]))
            if k=='late':late[y][x]=(1.,0.,0.,0.)
    install(blocked,late)
    print('negative resolution',flush=True)
    after,other=chain.draw_probe(r,data,options)
    results={}
    for k,sites in groups.items():
        received=[p for q in sites for p in candidates[q]]
        escapes=sum(other[y][x][3]>0. for x,y in received)
        delta=sum(after[y][x]!=off[y][x] for x,y in received)
        require(len(received)>0 and escapes==delta==0,(k,escapes,delta))
        results[k]=dict(sky_pixels=len(sites),water_pixels=len(received),escapes=escapes,rgba_changed_vs_fallback=delta)
    if args.plate:
        lo=max(0,min(y for x,y in ordinary|recovered_points)-3)
        hi=min(h,max(y for x,y in ordinary|recovered_points)+4)
        board=[[(13,25,36)]*(2*w+12) for _ in range(hi-lo+20)]
        draw_text(board,4,4,'DIRECT SEED')
        draw_text(board,w+8,4,'CLEAR SKY RECOVERY')
        for y in range(lo,hi):
            for x in range(w):
                k=hi-y+14
                if (x,y) in ordinary:
                    board[k][4+x]=board[k][8+w+x]=(72,170,171)
                if (x,y) in recovered_points:
                    board[k][4+x]=(63,80,96)
                    board[k][8+w+x]=(255,188,103)
        png(args.plate,board)
    return dict(ok=True,shader_sha256=digest,driver=r.gl,display=[1280,720],crop=crop,elevation_deg=args.angle,primary=regular,
                conflicting_heights_rejected=len(tested),final_depth_rejected=len(recovered_points),
                recovered=len(recovered_points),changed=changes,distinct_sky_sites=len(candidates),
                clear_target=len(open_targets),target_only=target_only,distinct_sky_seeds=len(height_seeds),
                recovered_plain=sum(len(v) for (x,y),v in candidates.items() if not x%2),
                recovered_overlay=sum(len(v) for (x,y),v in candidates.items() if x%2),
                false_cloud=wrong,negative=results,
                scope='One native indexed cloud grid, analytic calm lake, off-axis crop. Actual sky, textured celestial, cloud, early glass, deferred, composite1 OpenGL. Sky tags are combined by CPU with the declared blend factors. Missing, terrain, depth and late depth/overlays are controlled buffer inputs. A site is a clear angular seed or, if that ray already sees a cloud, its clear projected target. CPU mirror intersects authored world cells. The disabled reference clears only the sky sentinel. No game, Iris binding, native frame timing, or motion continuity claim.')
with tempfile.TemporaryDirectory(dir=out.parent,prefix='clear-seed-') as tmp:
    report=test(quad.make_runner(Path(tmp)))
    require(o.gpu.shader_digest()==digest,'Shader mutation')
    with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)
    print('PASS',out)
