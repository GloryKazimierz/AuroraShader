"""Native baseline for grazing lake-bed SSR, lower dry banks, and the edge of a water primitive."""
import argparse
import json
import math
import struct
import tempfile
from pathlib import Path

import compile_glsl
import validate_gpu
import validate_gpu_waterfall_impact as terrain
from validate_gpu import Runner, require
from validate_gpu_depth import matrix_uniform
from validate_water_depth import perspective_matrix

WIDTH, HEIGHT = 160, 96
FOCAL = 360.0 / math.tan(math.radians(35))
CASES = ('shallow-lake', 'standing', 'low-dry-bank', 'exact-lip', 'five-cm-lip')
OPTIONS = dict(WATER_OPTICS=0, WATER_STYLE=1, SCENE_COLOR_MODE=1, SKY_STYLE=0,
               WATER_WAVES=1, WATER_WAVE_STRENGTH=.6, WATER_WAVE_SPEED=1,
               WATER_SURFACE_DETAIL=1, WATER_SCREEN_REFLECTIONS=1, WATER_REFLECTION_STEPS=64,
               WATER_REFLECTION_STRENGTH=.35, WATER_DEPTH_TINT=0, WATER_FALLING_STREAKS=0,
               FOG_ENABLED=0, SHADOWS_ENABLED=False)


def camera_for(case):
    standing = case == 'standing'
    pitch, azimuth, height = (2., 45., 1.6) if standing else (3., 90., .25)
    target = (24., 0., 24.) if standing else (32., 0., 80.)
    az = math.radians(azimuth)
    distance = height / math.tan(math.radians(pitch))
    camera = terrain.Camera((target[0] + distance * math.sin(az), height,
                             target[2] + distance * math.cos(az)), target)
    projection = [list(row) for row in perspective_matrix(70., WIDTH/HEIGHT, .05, 256.)]
    projection[0][0], projection[1][1] = 2*FOCAL/WIDTH, 2*FOCAL/HEIGHT
    # A real central pixel is centred on the viewing axis.
    projection[0][2], projection[1][2] = -1./WIDTH, -1./HEIGHT
    camera.proj, camera.focal = projection, FOCAL
    return camera, target, pitch, azimuth


def camera_ray(camera, x, y):
    return terrain.add(camera.forward, terrain.add(
        terrain.scale(camera.right, (x-WIDTH//2)/FOCAL),
        terrain.scale(camera.up, (y-HEIGHT//2)/FOCAL)))


def lake_limits(target,case):
    sx,_,sz=target
    edge={'low-dry-bank':.04,'exact-lip':0.,'five-cm-lip':.05}.get(case)
    # The halves behind the camera do not reflect into this crop. The far limits
    # include the 64 metre trace interval. Edge cases genuinely end at their listed lip.
    return (sx-64 if edge is None else sx-edge,sx+10,sz-64 if case=='standing' else sz-10,sz+10)


def footprint(location,bounds):
    x,z=location;lo,hi,low,high=bounds
    clearance=min(x-lo,hi-x,z-low,high-z)
    if clearance > .02:
        return 'water'
    if clearance < -.02:
        return 'dry'
    return 'edge'


def water_mesh(path, camera, target, case):
    sx, _, sz = target
    lines = [name+' '+' '.join(map(str, matrix_uniform(m))) for name, m in
             (('projection', camera.proj), ('modelview', camera.model))]
    dry = case == 'low-dry-bank'
    slope = .035 if dry else 0.
    geom_normal = terrain.unit((-slope, 1., 0.))
    edge = {'low-dry-bank': .04, 'exact-lip': 0., 'five-cm-lip': .05}.get(case)
    xmin,xmax,zmin,zmax=lake_limits(target,case)
    for tx in range(math.floor(xmin), int(xmax)):
        for tz in range(int(zmin), int(zmax)):
            left = max(tx, sx-edge) if edge is not None else tx
            if left >= tx+1: continue
            corners = ((left,tz), (left,tz+1), (tx+1,tz+1), (tx+1,tz))
            order = (0,1,2,0,2,3) if (tx+tz)%2 else (0,1,3,1,2,3)
            for i in order:
                x,z = corners[i]
                pos = (x, slope*(x-sx), z)
                centre = (tx+.5, -.5, tz+.5)
                packed = tuple(math.trunc(64*(a-b)) for a,b in zip(centre,pos))
                values = (*terrain.sub(pos,camera.eye), *geom_normal, (0,0,1,1)[i], (0,1,1,0)[i],
                          .5/16,15.5/16,10001,1,*packed,0.)
                lines.append('vertex '+' '.join(map(str,values)))
    path.write_text('\n'.join(lines)+'\n', encoding='ascii')


def opaque_snapshot(camera, target, case):
    color, depth = [], []
    for y in range(HEIGHT):
        row_color, row_depth = [], []
        for x in range(WIDTH):
            ray = camera_ray(camera,x,y)
            t = (-.5-camera.eye[1])/ray[1] if ray[1] < 0 else math.inf
            rgba, raw = (0.,0.,0.,0.), 1.
            if .05 < t < 256:
                point = terrain.add(camera.eye,terrain.scale(ray,t))
                pattern = 1.1*math.floor(point[0]*1.25) + 2.1*math.floor(point[2]*1.5)
                v = .15+.60*(.5+.5*math.sin(pattern))
                rgba, raw = (v,.61*v+.05,.31*v+.06,1.), camera.raw(t)
            if case == 'low-dry-bank' and ray[0] < 0:
                wall = (target[0]-8.-camera.eye[0])/ray[0]
                if .05 < wall < t and -.26 < camera.eye[1]+wall*ray[1] < -.003:
                    rgba, raw = (3.,.42,.13,1.), camera.raw(wall)
            row_color.append(rgba)
            row_depth.append((round(raw*16777215.)/16777215.,0.,0.,1.))
        color.append(row_color)
        depth.append(row_depth)
    return [('gtexture',[[(.11,.22,.26,.7)]],'RGBA32F'), ('lightmap',[[(1.,1.,1.,1.)]],'RGBA32F'),
            ('colortex5',color,'RGBA16F'),('colortex6',depth,'R32F'),('depthtex1',depth,'R32F')]


def observed_source():
    source = compile_glsl.expand(compile_glsl.SHADERS/'gbuffers_water.fsh')
    edits = [
        ('vec3 applyWaterScreenReflection(vec3 tinted',
         'vec4 rayEvidence=vec4(-1.0); vec4 endpointEvidence=vec4(-1.0); vec4 crossingEvidence=vec4(-1.0);\nvec3 applyWaterScreenReflection(vec3 tinted'),
        ('    // Replace the fallback contribution;',
         '''    vec3 physical;
    if (waterTraceUnproject(pixel,texelFetch(colortex6,pixel,0).r,textureSize(colortex6,0),physical)) {
        vec3 up=celestialUnit(upPosition);
        rayEvidence=vec4(dot(reflectedDirection,up),dot(reflectedDirection,originalNormalView),distance,confidence);
        endpointEvidence=vec4(vec2(pixel),dot(physical-surfaceView,up),radiance.r);
        float towardPlane=dot(reflectedDirection,originalNormalView);
        if (towardPlane<-.00001) {
            float crossing=-.01/towardPlane;
            vec3 world=viewToPlayerPosition(origin+reflectedDirection*crossing);
            crossingEvidence=vec4(world.xz,crossing,1.);
        }
    }
    // Replace the fallback contribution;'''),
        ('void main() {',
         'layout(location=1) out vec4 observedRay;\nlayout(location=2) out vec4 observedEndpoint;\nlayout(location=3) out vec4 observedCrossing;\nvoid main() {'),
        ('    color.rgb = applyLateAtmosphericFog(color.rgb, fogView);',
         '    observedRay=rayEvidence; observedEndpoint=endpointEvidence; observedCrossing=crossingEvidence;\n    color.rgb = applyLateAtmosphericFog(color.rgb, fogView);'),
    ]
    for old,new in edits:
        require(source.count(old)==1,'Expected exactly one production observation point: '+old)
        source=source.replace(old,new)
    return source


def triangle_edge_distance(camera, x, y):
    ray=camera_ray(camera,x,y)
    point=terrain.add(camera.eye,terrain.scale(ray,-camera.eye[1]/ray[1]))
    wx,_,wz=point
    fx,fz=wx%1.,wz%1.
    diagonal=abs(fx-fz) if (math.floor(wx)+math.floor(wz))%2 else abs(fx+fz-1.)
    return min(fx,1.-fx,fz,1.-fz,diagonal/math.sqrt(2.))


def exercise(runner, case, source, require_historical):
    camera,target,pitch,azimuth=camera_for(case)
    mesh=runner.scratch/(case+'.mesh')
    water_mesh(mesh,camera,target,case)
    textures=opaque_snapshot(camera,target,case)
    uniforms=camera.uniforms(8.)
    optional=[n for n,t,f in textures]+[n for n,t,v in uniforms]
    flags=dict(OPTIONS,WATER_WAVES=0 if case=='low-dry-bank' else 1)
    pair=runner.pair('gbuffers_water',flags,source)
    full=runner.render(case+' mirror',pair,WIDTH,HEIGHT,textures,uniforms,optional=optional,terrain_mesh=mesh,
                       extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA32F'),(3,3,'RGBA32F')),capture_all=True)
    def attachment(index):
        return list(struct.iter_unpack('<4f',Path(str(runner.last_output)+'.slot'+str(index)).read_bytes()))
    rays,points,crossings=attachment(1),attachment(2),attachment(3)
    plain=runner.render(case+' reflection off',runner.pair('gbuffers_water',dict(flags,WATER_SCREEN_REFLECTIONS=0)),
                        WIDTH,HEIGHT,textures,uniforms,optional=optional,terrain_mesh=mesh)
    counts={key:0 for key in ('wet_bed_after_water','wet_bed_without_proven_crossing','dry_floor_after_water','dry_floor_with_open_ray','dry_bank_air_side','unclassified')}
    bounds=lake_limits(target,case)
    opaque_depth=next(tex for name,tex,fmt in textures if name=='colortex6')
    wet = dry = 0
    center_record = None
    maximum=alpha=0.
    bins=[0]*4
    for i,(ray,point,crossing) in enumerate(zip(rays,points,crossings)):
        x,y=i%WIDTH,i//WIDTH
        alpha=max(alpha,abs(full[y][x][3]-plain[y][x][3]))
        if ray[3]<=0 or ray[0]>=0: continue
        maximum=max(maximum,max(abs(a-b) for a,b in zip(full[y][x][:3],plain[y][x][:3])))
        hx, hy = map(int, point[:2])
        require(0 <= hx < WIDTH and 0 <= hy < HEIGHT, case + ' returned an invalid opaque texel')
        raw = opaque_depth[hy][hx][0]
        distance=camera.proj[2][3]/(2.*raw-1.+camera.proj[2][2])
        endpoint=terrain.add(camera.eye,terrain.scale(camera_ray(camera,hx,hy),distance))
        end=footprint((endpoint[0],endpoint[2]),bounds)
        crossed=None;cross_xz=None
        if crossing[3]>0. and 0.<crossing[2]<ray[2]-.001:
            cross_xz=(crossing[0]+camera.eye[0],crossing[1]+camera.eye[2]);crossed=footprint(cross_xz,bounds)
        category='unclassified'
        if point[3]>2.9 and end=='dry' and ray[1]>0. and point[2]<0.:
            dry+=1;category='dry_bank_air_side'
        elif crossed!='edge' and end!='edge' and point[3]<2.9 and abs(endpoint[1]+.5)<.003:
            if end=='water' and crossed=='water':category='wet_bed_after_water'
            elif end=='water':category='wet_bed_without_proven_crossing'
            elif crossed=='water':category='dry_floor_after_water'
            else:category='dry_floor_with_open_ray'
        counts[category]+=1
        if i == HEIGHT//2*WIDTH + WIDTH//2:
            center_record = dict(category=category, endpoint_world_xyz=endpoint, endpoint_footprint=end,
                                 actual_crossing_world_xz=cross_xz, crossing_footprint=crossed)
        if category=='wet_bed_after_water':
            wet+=1
            if case=='shallow-lake':
                dist=triangle_edge_distance(camera,x,y)
                bins[0 if dist<.002 else 1 if dist<.01 else 2 if dist<.04 else 3]+=1
    center=HEIGHT//2*WIDTH+WIDTH//2
    require(alpha==0.,case+' changed transparency')
    if case=='low-dry-bank':require(dry>300 and rays[center][3]>.9,'Legitimate physically visible dry bank was lost')
    if require_historical and case in ('shallow-lake','standing'):
        require(wet>0 and center_record and center_record['category']=='wet_bed_after_water' and rays[center][3]>.9,case+' no longer reproduces the pinned wet-bed mirror')
    if case in ('exact-lip', 'five-cm-lip'):
        require(counts['dry_floor_with_open_ray'] > 25,
                case + ' lost the dry ground reached through open air')
    sample = dict(valid=False)
    if center_record is not None:
        sample = dict(valid=True, world_classification=center_record, ray_world_up=rays[center][0],
                      ray_geometric_normal=rays[center][1], distance_m=rays[center][2], confidence=rays[center][3],
                      opaque_texel=points[center][:2], opaque_y_relative_to_water=points[center][2],
                      with_mirror=full[HEIGHT//2][WIDTH//2], without_mirror=plain[HEIGHT//2][WIDTH//2])
    return dict(scene=case,eye_xyz=camera.eye,source_xyz=target,pitch_deg=pitch,azimuth_from_positive_z_deg=azimuth,
                strict_wet_bed_hits=wet,verified_dry_bank_hits=dry,classification=counts,finite_water_bounds_xz=bounds,alpha_error=alpha,peak_mirror_delta_linear_rgb=maximum,
                lake_wet_hits_by_source_edge_distance_m=dict(zip(('<.002','.002-.01','.01-.04','>=.04'),bins)) if case=='shallow-lake' else None,
                center=sample)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=compile_glsl.SHADERS)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--expect-known-issue',action='store_true',help='Require the historical wet-bed artefact at the reference pixels; omit when evaluating a fix')
    parser.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=parser.parse_args()
    terrain.W,terrain.H=WIDTH,HEIGHT
    compile_glsl.SHADERS=validate_gpu.SHADERS=args.shaders.resolve()
    compile_glsl.expand.cache_clear()
    report=args.report.resolve()
    require(not report.exists(),'Choose a new report path')
    before=validate_gpu.shader_digest()
    with tempfile.TemporaryDirectory(prefix='lake-ssr-',dir=report.parent) as scratch:
        runner=Runner(Path(scratch),args.cxx)
        source=observed_source()
        cases=[exercise(runner,case,source,args.expect_known_issue) for case in CASES]
        after=validate_gpu.shader_digest(); require(before==after,'Shader tree changed during capture')
        data=dict(shader_sha256_before=before,shader_sha256_after=after,require_historical=args.expect_known_issue,gl=runner.gl,width=WIDTH,height=HEIGHT,
                  equivalent_full_viewport=[1280,720],vertical_fov_deg=70,seconds=8,
                  scope='Characterization of actual forward terrain shaders on analytic opaque depths. Cases record the current wet-bed mirror and legitimate below-horizon dry shore. Counts may vary across drivers. No Minecraft runtime frame is claimed.',cases=cases)
    with report.open('x',encoding='utf8',newline='\n') as handle:
        handle.write(json.dumps(data,indent=2)+'\n')
    for row in cases:
        print(row['scene'], row['strict_wet_bed_hits'], 'submerged bed,',
              row['verified_dry_bank_hits'], 'dry wall,', row['classification']['dry_floor_with_open_ray'],
              'open-air ground, alpha error', row['alpha_error'])


if __name__=='__main__':
    main()
