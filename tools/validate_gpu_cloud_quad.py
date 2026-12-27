"""Check Iris cloud-quad coverage with indexed native draws and an independent mirror."""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import validate_gpu_cloud_reflection as chain
import validate_cloud_water_observation as obs
from render_water_bench import png, draw_text

ORIGINAL_MESH=obs.cloud_sheet_mesh
W,H=obs.W,obs.H


def make_runner(work):
    # Keep the common harness local, installing only the cloud-specific blend
    # and indexed fixture geometry. Other programs keep its original path.
    root=obs.gpu.ROOT
    cpp=(root/'tools/gpu_harness.cpp').read_text(encoding='utf8')
    stub='void drawTerrainMesh(const std::string& path, GLuint program) {'
    begin=stub+'\n    auto mesh = readTerrainMesh(path);'
    code=Path(__file__).with_name('cloud_quad_fixture.inc').read_text(encoding='utf-8-sig')
    blend='factors(spec.additiveTarget,GL_ONE,GL_ONE,GL_ONE,GL_ONE);'
    obs.gpu.require(cpp.count(begin)==1 and cpp.count(blend)==1,'Shared native harness changed')
    cpp=cpp.replace(begin,code+'\n'+begin+'\n    if (path.find(".quad.mesh")!=std::string::npos) { drawIndexedCloudQuad(mesh); return; }')
    path=work/'tools';path.mkdir()
    (path/'gpu_harness.cpp').write_text(cpp.replace(blend,'factors(spec.additiveTarget,GL_ONE,GL_ZERO,GL_ONE,GL_ONE);'),encoding='utf8')
    obs.gpu.ROOT=work
    try:r=obs.gpu.Runner(work,shutil.which('g++'))
    finally:obs.gpu.ROOT=root
    r.full_pixel_reference=False
    r.reference_bypasses=0
    orig=r.pair

    def pair(program,options=None,wrapper=None):
        v,f=orig(program,options,wrapper)
        for file in (v,f):
            text=file.read_text(encoding='utf8')
            header,body=text.split('\n',1)
            if r.full_pixel_reference and program=='composite1' and file==f:
                anchor='if (cloudObservedCell(origin, containing, size, up, cloudView, y, borrowed, record))'
                if anchor not in body:
                    anchor=anchor.replace('borrowed, ','')  # also inspect earlier releases
                obs.gpu.require(body.count(anchor)==1,'Release cell-intersection entry changed')
                body=body.replace(anchor,anchor.replace('if (','if (false && ',1))
                r.reference_bypasses+=1
            obs.gpu.require(header.startswith('#version'),'GLSL preamble changed')
            file.write_text(header+'\n#define MC_VERSION 12111\n#define IRIS_VERSION 11005\n'+body,encoding='utf8')
        return v,f
    r.pair=pair
    return r


def point(camera,x,y):
    ray=camera.ray(x,y)
    if ray[1]<=0.:return None
    return obs.terrain.add(camera.eye,obs.terrain.scale(ray,(128.-camera.eye[1])/ray[1]))


def opening(c,v):
    z=[pt[2] for y in range(H) if (pt:=point(c,80,y)) is not None]
    choices=[]
    for y in range(H):
        pt=point(v,80,y)
        if pt is not None and -568.<pt[2]<-455.:
            choices.append((min(abs(pt[2]-a) for a in z),pt[2]))
    delta,target=max(choices)
    h=min(.22,.35*delta)
    obs.gpu.require(h>.05,'Subpixel slit vanished')
    return target-h,target+h


def borders(gap,keep):
    left=(-150.,-12.,-670.,-375.)
    rest=[(12.,135.,-645.,-405.),(-55.,-12.,-239.,-207.)]
    if gap is None:return [left,*rest]
    a,b,c,d=left
    lo,hi=gap
    return [(a,b,c,lo),(a,b,hi,d),*([(a,b,lo,hi)] if keep else []),*rest]


def mesh_factory(gap,keep,reverse):
    def mesh(camera,alt,path,*args,**kwargs):
        name=path.with_suffix('.quad.mesh')
        ORIGINAL_MESH(camera,alt,name,gap=gap,keep_strip=keep)
        if reverse:
            lines=name.read_text().splitlines()
            vertices=lines[2:];rotated=[]
            for i in range(0,len(vertices),6):
                face=vertices[i:i+6]
                rotated.extend(face[j] for j in (0,5,2,0,2,1))
            name.write_text('\n'.join(lines[:2]+rotated)+'\n',encoding='ascii')
        return name
    return mesh


def assessment(r,c,v,case,gap,keep,reverse,skies):
    obs.cloud_sheet_mesh=mesh_factory(gap,keep,reverse)
    faces=borders(gap,keep)
    _,direct_depth,_=obs.cloud_draw(r,c,128.,1.,'unpacked-window-depth-'+case)
    rows={};full_count=0;oracle_count=0
    for mode in (1,2):
        chain.OPTIONS['WATER_REFLECTED_CLOUDS']=mode
        rgb,raw,tag=chain.capture(r,c,128.,1.,case+str(mode))
        carried,owner=chain.certify(r,c,rgb,raw,tag)
        fifth=obs.extract(r,1)
        if mode==2:
            for y in range(H):
                for x in range(W):
                    if rgb[y][x][3]<=0.:continue
                    rect=[point(c,x+dx,y+dy) for dx in (-.5,.5) for dy in (-.5,.5)]
                    within=any(all(p and x0<p[0]<x1 and z0<p[2]<z1 for p in rect)
                               for x0,x1,z0,z1 in faces)
                    complete=raw[y][x][0]<=-1.
                    if complete:
                        obs.gpu.require(within,(case,x,y,'unsafe complete flag'))
                        obs.gpu.require(carried[y][x][0]==raw[y][x][0] and carried[y][x][2]<-1.,'Full-pixel flag lost')
                    full_count+=int(complete);oracle_count+=int(within)
            obs.gpu.require(full_count>250 and abs(full_count-oracle_count)<4,(case,full_count,oracle_count))
        depth=direct_depth
        data,wet=obs.water_scene(c,skies[0],rgb,depth,owner,True,True)
        for y in range(H):
            for x in range(W):
                if not wet[y][x]:
                    data['textures']['colortex7'][y][x]=carried[y][x]
                    data['textures']['colortex5'][y][x]=fifth[y][x]
        options=dict(chain.OPTIONS,CELESTIAL_GLOW=1)
        on,probe=chain.draw_probe(r,data,options)
        if mode==1:off=obs.render_resolve(r,data,dict(options,WATER_REFLECTED_CLOUDS=0))
        normal=obs.render_resolve(r,data,options)
        obs.gpu.require(on==normal,'Diagnostic MRT changed producing draw')
        rows[mode]=(on,probe,rgb,depth,tag)
    oracle,_,_=obs.cloud_draw(r,v,128.,1.,'virtual-'+case)
    report={};flags={}
    for mode,(on,probe,rgb,depth,tag) in rows.items():
        accepts=leaks=changes=0;error=0.;pixels=[]
        for y in range(H):
            line=[]
            for x in range(W):
                accepted=probe[y][x][3]>0.;q=oracle[H-1-y][x]
                if accepted:
                    accepts+=1
                    if q[3]<=0.:leaks+=1
                    else:
                        share=obs.flat_mirror_share(c,x,y)
                        for k in range(3):
                            exact=off[y][x][k]+share*(q[k]-skies[1][H-1-y][x][k])
                            error=max(error,abs(on[y][x][k]-exact))
                    changes+=on[y][x]!=off[y][x]
                else:obs.gpu.require(on[y][x]==off[y][x],(case,mode,'unsupported sky changed'))
                line.append((254,68,59) if accepted and q[3]<=0. else (64,173,159) if accepted else (22,30,40))
            pixels.append(line)
        obs.gpu.require(accepts>200 and changes>200 and error<4e-5,(case,mode,accepts,changes,error))
        if mode==2:obs.gpu.require(leaks==0,(case,'strict reflection jumped into empty slit',leaks))
        flags[mode]=list(reversed(pixels))
        report[str(mode)]=dict(accepted=accepts,empty_mirror_false_cloud=leaks,changed=changes,max_mirror_rgb_error=error)
    obs.gpu.require(rows[1][2:]==rows[2][2:],'Non-12m faces must retain the same real color, depth and generic cloud tag')
    print(case,report,'full',full_count,oracle_count,flush=True)
    return dict(name=case,mode=report,gpu_full_pixel_sources=full_count,independent_full_pixel_sources=oracle_count),flags,(rows[1][2:],oracle)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--shaders',type=Path,default=Path(__file__).resolve().parents[1]/'shaders')
    ap.add_argument('--report',required=True,type=Path);ap.add_argument('--plate',required=True,type=Path)
    a=ap.parse_args();out,plate=a.report.resolve(),a.plate.resolve()
    obs.gpu.require(not out.exists() and not plate.exists(),'Supply new output paths')
    obs.cg.SHADERS=obs.gpu.SHADERS=a.shaders.resolve();obs.cg.expand.cache_clear()
    obs.terrain.W,obs.terrain.H=W,H
    digest=obs.gpu.shader_digest()
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='cloud-quad-') as tmp:
        r=make_runner(Path(tmp));c=obs.cam(4.);v=obs.cam(4.,True);gap=opening(c,v)
        skies=(obs.sky(r,c,1),obs.sky(r,v,1));records=[];plates=[];views=[]
        for case,hole,fill,rev in [('whole-face',None,False,False),('filled-slit',gap,True,False),
                                   ('open-slit',gap,False,False),('reverse-open',gap,False,True)]:
            rec,tiles,view=assessment(r,c,v,case,hole,fill,rev,skies)
            records.append(rec);plates.append(tiles);views.append(view)
        obs.gpu.require(views[1][0]==views[2][0],'Filled and open clouds must have identical direct color, depth and owner')
        mirror_diff=sum(a!=b for ar,br in zip(views[1][1],views[2][1]) for a,b in zip(ar,br))
        obs.gpu.require(mirror_diff>8 and records[2]['mode']['1']['empty_mirror_false_cloud']>5,'Missing true sampling counterexample')
        obs.gpu.require(records[3]['mode']['2']['accepted']==records[2]['mode']['2']['accepted'],'Opposite face winding disagreed')
        board=[[(14,21,30)]*(W*2) for _ in range((H+16)*2+17)]
        draw_text(board,3,2,'OBSERVED CENTERS');draw_text(board,W+3,2,'QUAD COVERAGE')
        for j,i in enumerate((0,2)):
            top=17+j*(H+16);draw_text(board,3,top,'WHOLE FACE' if i==0 else 'SUBPIXEL OPENING')
            for k in (1,2):
                for yy,line in enumerate(plates[i][k]):board[top+12+yy][(k-1)*W:k*W]=line
        png(plate,board)
        report=dict(ok=True,shader_sha256=digest,driver=r.gl,geometry='Indexed 0,1,2/0,2,3 quads; VSH gl_VertexID, native FSH, deferred, composite1; finite planar source, analytic calm water and independent mirrored cloud raster.',
                    MC_VERSION=12111,IRIS_VERSION=11005,cases=records,slit_width_m=gap[1]-gap[0],slit_world_z=gap,
                    direct_camera_rgba_depth_owner_identical=True,mirror_pixels_changed_by_slit=mirror_diff,
                    plate_legend='Teal = accepted real mirrored cloud. Red = accepted although independent mirror sees empty sky. Dark = fallback. Fixture classifications, not Minecraft screenshots.')
        with out.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,allow_nan=False)

if __name__=='__main__':main()
