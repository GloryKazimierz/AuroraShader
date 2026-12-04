"""Measure fixed-time contact continuity while the real packed-vertex camera orbits."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import math
from pathlib import Path
import statistics
import tempfile

import validate_gpu_waterfall_impact as imp
from render_water_bench import draw_text, png


def project(cam, p):
    delta = imp.sub(p, cam.eye)
    depth = imp.dot(delta, cam.forward)
    return (int(imp.W / 2 + cam.focal * imp.dot(delta, cam.right) / depth),
            int(imp.H / 2 + cam.focal * imp.dot(delta, cam.up) / depth))


def bilinear(img, cam, p):
    delta = imp.sub(p, cam.eye)
    depth = imp.dot(delta, cam.forward)
    x = imp.W / 2 + cam.focal * imp.dot(delta, cam.right) / depth - .5
    y = imp.H / 2 + cam.focal * imp.dot(delta, cam.up) / depth - .5
    i, j = math.floor(x), math.floor(y)
    imp.require(0 <= i < imp.W-1 and 0 <= j < imp.H-1, 'Probe outside viewport')
    u, v = x-i, y-j
    return ((1-u)*(1-v)*img[j][i] + u*(1-v)*img[j][i+1]
            + (1-u)*v*img[j+1][i] + u*v*img[j+1][i+1])


def take(r, eye, yaw):
    scene = imp.Scene('motion', eye=eye, packed=True, bottom=.001, sheet_z=-.001)
    cam = imp.Camera(eye, target=(.02, .12, .06), fov=29.)
    mesh = r.scratch/'motion.mesh'
    imp.write_mesh(mesh, scene, cam)
    depth = imp.front_depth(r, mesh, cam)
    # A single enabled capture contains the same receiver normals, light and
    # depth used by the control. Only the extra side evidence is present, and
    # the off consumer ignores it. The static suite redraws both producers.
    captured = imp.capture(r, mesh, cam, scene, 1)
    pre, post = [imp.composite(r, cam, scene, captured, depth, flag, debug=3)
                 for flag in (0, 1)]
    delta = [[b[0]-a[0] for a,b in zip(ra, rb)] for ra,rb in zip(pre,post)]
    imp.require(all(math.isfinite(v) for row in delta for v in row),'Nonfinite coverage')
    # Sample the same 1.40 x .16 m rectangle on the receiver for every eye.
    xs = [-.7+1.4*i/140 for i in range(141)]
    zs = [.05+.16*i/16 for i in range(17)]
    grid = [[bilinear(delta,cam,(x,0.,z)) for x in xs] for z in zs]
    profile = [sum(row[i] for row in grid)/len(grid) for i in range(len(xs))]
    average = statistics.mean(profile)
    adjacent = statistics.mean(abs(b-a) for a,b in zip(profile,profile[1:]))
    # A projected rectangular crop keeps the camera orientation explicit.
    uv = [project(cam,(x,0.,z)) for x in (-.91,.91) for z in (.005,.31)]
    x0,x1=max(0,min(x for x,y in uv)-3),min(imp.W,max(x for x,y in uv)+4)
    y0,y1=max(0,min(y for x,y in uv)-3),min(imp.H,max(y for x,y in uv)+4)
    size=3
    crop=[]
    for y in reversed(range(y0,y1)):
        row=[]
        for x in range(x0,x1):
            value=round(255*min(1.,max(0.,delta[y][x]*1.5)))
            row.extend([(value,value,value)]*size)
        crop.extend([row]*size)
    return (dict(yaw_deg=yaw,eye=eye,mean_coverage_increase=average,
                 fraction_interior_above_1_percent=sum(v>.01 for row in grid for v in row)/(len(xs)*len(zs)),
                 normalized_adjacent_column_variation=adjacent/max(.0001,average),
                 mean_per_world_column=profile),grid,crop,r.gl)


def check_camera_stability(report):
    # Freeze the animation to isolate flicker from rotation. The early
    # screen-centre-only detector lost stripes of legitimate receiving water.
    imp.require(min(f['fraction_interior_above_1_percent'] for f in report['frames']) > .85,
                'Contact band broke into stripes on the connected test pool')
    imp.require(max(f['fraction_flipping_one_percent'] for f in report['between_frames']) < .05,
                'Too many fixed world points switched coverage as the camera rotated')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=imp.compile_glsl.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=r'C:\msys64\ucrt64\bin\g++.exe')
    args=p.parse_args()
    imp.require(not args.report.exists() and not args.plate.exists(),'Fresh outputs required')
    imp.compile_glsl.SHADERS=imp.validate_gpu.SHADERS=args.shaders.resolve()
    imp.W,imp.H=480,270
    digest=imp.shader_digest()
    angles=(9.,10.,11.,12.,13.)
    with tempfile.TemporaryDirectory(prefix='packed-foam-orbit-',dir=imp.compile_glsl.ROOT.parent) as tmp:
        runner=imp.Runner(Path(tmp),args.cxx)
        def do(yaw):
            angle=math.radians(yaw);eye=(3.55*math.sin(angle),1.46,3.55*math.cos(angle))
            r=copy.copy(runner);r.face_programs={};r.depth_pair=None;r.sequence=0
            with tempfile.TemporaryDirectory(prefix='frame-',dir=tmp) as folder:
                r.scratch=Path(folder)
                token=take(r,eye,yaw)
                print(yaw, {k:v for k,v in token[0].items() if k!='mean_per_world_column'},flush=True)
                return token
        with ThreadPoolExecutor(max_workers=2) as pool:
            captures=list(pool.map(do,angles))
    imp.require(imp.shader_digest()==digest,'Sources changed in flight')
    frames,grids,crops,drivers=zip(*captures)
    imp.require(all(gl==drivers[0] for gl in drivers),'Driver changed')
    probes=list(zip(*[[v for row in grid for v in row] for grid in grids]))
    indiv=[dict(from_deg=a,to_deg=b,mean_abs_reprojected_coverage_delta=statistics.mean(
               abs(v-u) for ra,rb in zip(s,t) for u,v in zip(ra,rb)),
               fraction_flipping_one_percent=statistics.mean((u>.01)!=(v>.01)
                  for ra,rb in zip(s,t) for u,v in zip(ra,rb)))
           for a,b,s,t in zip(angles,angles[1:],grids,grids[1:])]
    stats=dict(ok=True,shader_sha256=digest,gl=drivers[0],viewport=[imp.W,imp.H],
               fixed_time_seconds=17,probe_rectangle_m=[-.70,.70,.05,.21],
               probes_per_frame=len(probes),frames=frames,between_frames=indiv,
               always_above_one_percent=sum(all(v>.01 for v in group) for group in probes),
               ever_above_one_percent=sum(any(v>.01 for v in group) for group in probes),
               scope='Actual packed 1mm recessed water mesh, native gbuffers_water and production composite1 foam diagnostic. Camera orbits at fixed clock; diagnostic increase is bilinearly sampled at the same physical points. Fractal masks and projection affect partial coverage. No Minecraft capture or performance measurement.')
    check_camera_stability(stats)
    width=max(len(crop[0]) for crop in crops)
    plate=[]
    for frame,crop in zip(frames,crops):
        header=[[(21,27,33)]*width for _ in range(16)]
        draw_text(header,6,4,'YAW '+str(frame['yaw_deg'])+' / COVERAGE DELTA X1.5 / CROP 3X')
        plate+=header+[row+[(14,18,22)]*(width-len(row)) for row in crop]
    png(args.plate,plate)
    with args.report.open('x',encoding='utf8') as stream:
        json.dump(stats,stream,indent=2,allow_nan=False)


if __name__=='__main__':
    main()
