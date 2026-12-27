"""Guarded shallow-water SSR on the native driver using actual shadow, water and composite1 programs.

python -B tools/validate_gpu_lake_guard.py --output lake-guard.json --cxx g++
Run on Windows with a compatible native compiler and an OpenGL 3.3 compatibility driver.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl
import lake_guard_capture as gpu
import validate_gpu
import validate_gpu_lake_mirror as lake
from validate_gpu import require

CASES = ('shallow-lake','standing','low-dry-bank','exact-lip','five-cm-lip','dry-channel','turn')
V = lake.terrain

def cut_channel(path, camera, target):
    """Remove three millimetres from each tile sharing the channel after its mouth."""
    sx,_,sz = target
    lines = path.read_text(encoding='ascii').splitlines()
    for i,line in enumerate(lines):
        if not line.startswith('vertex '):
            continue
        values = list(map(float,line.split()[1:]))
        x,z = values[0]+camera.eye[0],values[2]+camera.eye[2]
        cx,cz = x+values[12]/64.,z+values[14]/64.
        if cx<sx and abs(z-sz)<1e-6:
            shift = math.copysign(.003,cz-sz)
            values[2] += shift
            values[14] = math.trunc((cz-z-shift)*64.)
            lines[i] = 'vertex '+' '.join(map(str,values))
    path.write_text('\n'.join(lines)+'\n',encoding='ascii')

def footprint(point, bounds, case, target):
    state = lake.footprint((point[0],point[2]),bounds)
    if state!='water' or case!='dry-channel':
        return state
    x,z = point[0]-target[0],abs(point[2]-target[2])
    if x>.0003 or z>.0033:
        return state
    if x>-.0003 or z>=.0027:
        return 'edge'
    return 'dry'

def records(camera, target, case, stage, rays, ends, depth, bounds):
    slope = .035 if case=='low-dry-bank' else 0.
    normal = V.unit((-slope,1.,0.))
    points = {}
    for y,row in enumerate(rays):
        for x,observed in enumerate(row):
            vertical,distance,confidence,decision = observed
            if (decision!=1. and not 2.<=decision<=3.) or vertical>=0. or confidence<=0.:
                continue
            hx,hy,dx,dz = ends[y][x]
            hx,hy = int(hx),int(hy)
            require(0<=hx<gpu.W and 0<=hy<gpu.H,'Ray returned an invalid hit texel')
            raw = depth[hy][hx][0]
            t = camera.proj[2][3]/(2.*raw-1.+camera.proj[2][2])
            solid = V.add(camera.eye,V.scale(lake.camera_ray(camera,hx,hy),t))
            view = lake.camera_ray(camera,x,y)
            t = (slope*(camera.eye[0]-target[0])-camera.eye[1])/(view[1]-slope*view[0])
            surface = V.add(camera.eye,V.scale(view,t))
            bias = normal if stage=='forward' else (0.,1.,0.)
            origin = V.add(surface,V.scale(bias,.01))
            ray = (dx,vertical,dz)
            rate = V.dot(ray,normal)
            t = -V.dot(V.sub(origin,surface),normal)/rate if rate<-.00001 else -1.
            crossing = None
            cross_state = 'none'
            if 0.<t<distance-.001:
                crossing = V.add(origin,V.scale(ray,t))
                cross_state = footprint(crossing,bounds,case,target)
            end = footprint(solid,bounds,case,target)
            if end=='edge' or cross_state=='edge':
                tag = 'unclassified'
            elif case=='low-dry-bank' and abs(solid[0]-(target[0]-8.))<.02 and end=='dry' and rate>0.:
                tag = 'dry_bank'
            elif abs(solid[1]+.5)>.003:
                tag = 'unclassified'
            elif end=='water':
                tag = 'wet_after_crossing' if cross_state=='water' else 'wet_without_crossing'
            else:
                tag = 'dry_after_crossing' if cross_state=='water' else 'open_dry_ground'
            points[(x,y)] = dict(kind=tag, guarded=decision>=2., optical_weight=decision-2. if decision>=2. else 0., water=surface, crossing=crossing, solid=solid, confidence=confidence)
    return points

def summarize(base, result, points):
    counts = Counter(p['kind'] for p in points.values())
    removed = Counter(p['kind'] for p in points.values() if p['guarded'])
    weights = [p['optical_weight'] for p in points.values() if p['guarded']]
    distribution = dict(zero=sum(w==0. for w in weights), partial=sum(0.<w<1. for w in weights),
                        full=sum(w==1. for w in weights), maximum=max(weights,default=0.))
    outside,alpha,maximum = 0.,0.,0.
    for y,row in enumerate(base):
        for x,p in enumerate(row):
            q = result[y][x]
            alpha = max(alpha,abs(p[3]-q[3]))
            difference = max(abs(p[i]-q[i]) for i in range(3))
            if points.get((x,y),{}).get('guarded'):
                maximum=max(maximum,difference)
            else:
                outside=max(outside,difference)
    require(not alpha and not outside,'Alpha or unrelated RGB changed')
    require(set(removed).issubset({'wet_after_crossing'}),'Guard erased a dry or unclassified hit')
    return dict(downward_hits=dict(counts),guarded=dict(removed),optical_weight=distribution,max_guarded_rgb=maximum,
                max_unrelated_rgb=outside,max_alpha=alpha,center=points.get((gpu.W//2,gpu.H//2)))

def frame(runner,camera,target,case,geometry_case,light,matrices,flags):
    path = runner.scratch/'camera.mesh'
    lake.water_mesh(path,camera,target,geometry_case)
    if case=='dry-channel':
        cut_channel(path,camera,target)
    raw = lake.opaque_snapshot(camera,target,geometry_case)+light
    uniforms = camera.uniforms(8.)+matrices
    off,normal,owner,_,_ = gpu.forward(runner,path,raw,uniforms,flags,0)
    on,_,_,found,ends = gpu.forward(runner,path,raw,uniforms,flags,1)
    depth = next(t for n,t,_ in raw if n=='colortex6')
    bounds = lake.lake_limits(target,geometry_case)
    forward = records(camera,target,case,'forward',found,ends,depth,bounds)
    # Identical source-over input in both composites isolates the consumer's own decision.
    buffers = gpu.composite_inputs(raw,off,normal,owner)
    base,_,_ = gpu.composite(runner,buffers,uniforms,flags,0)
    image,found,ends = gpu.composite(runner,buffers,uniforms,flags,1)
    consumer = records(camera,target,case,'composite',found,ends,depth,bounds)
    return {'forward':(off,on,forward),'composite':(base,image,consumer)}

def pose(camera,target,delta):
    d = V.sub(target,camera.eye)
    s,c = math.sin(math.radians(delta)),math.cos(math.radians(delta))
    changed = V.Camera(camera.eye,V.add(camera.eye,(d[0]*c+d[2]*s,d[1],-d[0]*s+d[2]*c)))
    changed.proj,changed.focal = camera.proj,camera.focal
    return changed

def turn_stats(old,new,camera):
    base,on,one = old
    fresh,now,two = new
    eligible=flips=0
    changes=[]
    for (x,y),point in one.items():
        if point['kind']!='wet_after_crossing':
            continue
        offset=V.sub(point['water'],camera.eye)
        depth=V.dot(offset,camera.forward)
        if depth<=.05:
            continue
        xx=math.floor(gpu.W*.5+.5+camera.focal*V.dot(offset,camera.right)/depth)
        yy=math.floor(gpu.H*.5+.5+camera.focal*V.dot(offset,camera.up)/depth)
        other=two.get((xx,yy))
        if not other or other['kind']!='wet_after_crossing':
            continue
        if min(point['confidence'],other['confidence'])<.9 or math.dist(point['water'],other['water'])>.025 or math.dist(point['solid'],other['solid'])>.15:
            continue
        change = [fresh[yy][xx][i]-base[y][x][i] for i in range(3)]
        if max(map(abs,change))>.01:
            continue
        eligible+=1
        flips+=point['guarded']!=other['guarded']
        changes.append(max(abs(now[yy][xx][i]-on[y][x][i]-change[i]) for i in range(3)))
    require(eligible>40,'Too few reproducible high-confidence wet points during rotation')
    require(flips==0,'Guard changes classification on stable wet points during rotation')
    return dict(stable_wet_pairs=eligible,classification_flips=flips,max_added_linear_rgb=max(changes))

def evaluate(runner,requested,angles):
    snapshots=[];turns=[]
    for case in requested:
        geometry_case='shallow-lake' if case in ('dry-channel','turn') else case
        camera,target,_,_=lake.camera_for(geometry_case)
        if case=='dry-channel':
            original=camera
            camera=V.Camera(V.add(original.eye,(.02,0.,0.)),V.add(target,(.02,0.,0.)))
            camera.proj,camera.focal=original.proj,original.focal
        mesh=runner.scratch/'light-input.mesh'
        lake.water_mesh(mesh,camera,target,geometry_case)
        if case=='dry-channel':
            cut_channel(mesh,camera,target)
        flags=dict(gpu.FLAGS,WATER_WAVES=0 if case=='low-dry-bank' else 1)
        for angle in ([42.] if case=='turn' else angles):
            light,matrices=gpu.shadow_inputs(runner,camera,target,geometry_case,mesh,angle,flags)
            if case=='turn':
                previous=None
                for yaw in (-.5,0.,.5):
                    changed=pose(camera,target,yaw)
                    current=frame(runner,changed,target,case,geometry_case,light,matrices,flags)
                    if previous:
                        results={stage:turn_stats(previous[stage],current[stage],changed) for stage in current}
                        turns.append(dict(from_yaw=last,to_yaw=yaw,stages=results))
                    previous,last=current,yaw
                continue
            values=frame(runner,camera,target,case,geometry_case,light,matrices,flags)
            stats={stage:summarize(*value) for stage,value in values.items()}
            for stage,entry in stats.items():
                if case=='shallow-lake':
                    require(entry['guarded'].get('wet_after_crossing',0)>100 and entry['max_guarded_rgb']>.001,'Guard is inactive on the wet lake')
                elif case=='standing' and stage=='forward':
                    require(entry['guarded'].get('wet_after_crossing',0)>5,'Standing view missed the wet lake')
                elif case=='low-dry-bank':
                    require(entry['downward_hits'].get('dry_bank',0)>100,'Sloped bank control was not rendered')
                elif case in ('exact-lip','five-cm-lip'):
                    require(entry['downward_hits'].get('open_dry_ground',0)>40,'Dry-lip control was not rendered')
                elif case=='dry-channel':
                    center=entry['center']
                    require(center and center['kind']=='open_dry_ground' and not center['guarded'],'6 mm dry channel lost its centre reflection')
            snapshots.append(dict(case=case,eye=camera.eye,light_angle_from_zenith=angle,stages=stats))
    return snapshots,turns

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--cxx',default=shutil.which('g++') or 'g++')
    parser.add_argument('--expect-shader-sha256')
    parser.add_argument('--cases',nargs='+',choices=CASES,default=CASES)
    parser.add_argument('--angles',nargs='+',type=float,choices=(0.,42.),default=[0.,42.])
    args=parser.parse_args()
    output=args.output.resolve()
    require(not output.exists() and output.parent.is_dir(),'Choose an unused report path with an existing parent')
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    before=validate_gpu.shader_digest()
    if args.expect_shader_sha256:
        require(before==args.expect_shader_sha256,'Shader digest does not match the requested tree')
    V.W,V.H=gpu.W,gpu.H
    with tempfile.TemporaryDirectory(prefix='lake-guard-',dir=output.parent) as td:
        runner=validate_gpu.Runner(Path(td),args.cxx)
        scenes,motion=evaluate(runner,args.cases,args.angles)
        gl=runner.gl
    after=validate_gpu.shader_digest()
    require(after==before,'Shader sources changed during the run')
    report=dict(shader_sha256_before=before,shader_sha256_after=after,gl=gl,
                scope='Native synthetic truth for production shadow, gbuffers_water and composite1. Central 160x96 camera crop of a 1280x720 view. The 512x384 light window covers 32x24 metres at the default texel density. Standing grazing receivers can have no composite hits. The composite comparison isolates the consumer. This is not an Iris gameplay or a timing test.',
                scenes=scenes,rotation=motion)
    with output.open('x',encoding='utf8') as out:
        json.dump(report,out,indent=2)
        out.write('\n')
    print('Passed native lake guard checks. Report:',output)

if __name__=='__main__':
    main()
