"""Angular integral of the directional solar highlight in a fixed water crop.

Paired GPU reads of composite1 on synthetic flat water. Each pixel carries
its center-sampled linear radiance times the solid angle of its ray cell.
This finite view is not a hemispherical flux integral or display brightness.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
from statistics import mean
from tempfile import TemporaryDirectory

import analytic_crops as crops
import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import solar_motion as motion
import validate_gpu as gpu
from validate_gpu import require
from solar_phases import REVISIONS, water_trees


PITCH = 35.
N = 192
FOV = 50.
SCALE = bench.f32(1/math.tan(math.radians(FOV/2)))
FOCAL = N*SCALE/2
INDICES = (0,3,6,9,12,15)


def camera(t):
    u = motion.camera(PITCH,t,0)
    p = [list(map(bench.f32,row)) for row in bench.perspective_matrix(FOV,1.,.05,256.)]
    require(p[0][0]==p[1][1]==SCALE,'Changed angular scale')
    changes = dict(gbufferProjection=bench.matrix_uniform(p),
                   gbufferProjectionInverse=bench.matrix_uniform(bench.inverse_matrix(p)),
                   viewWidth=(N,),viewHeight=(N,))
    return [(name,kind,changes.get(name,val)) for name,kind,val in u]


def weights():
    # Integral of (1+x*x+y*y)^(-3/2) over the rectangle in ray slopes.
    def corner(x,y):
        return math.atan2(x*y,math.sqrt(1+x*x+y*y))
    def cell(x0,x1,y0,y1):
        return corner(x1,y1)-corner(x0,y1)-corner(x1,y0)+corner(x0,y0)
    full,core,border = [],[],[]
    old_focal = 360./math.tan(math.radians(motion.FOV/2))
    cx,cy = 32./old_focal,60./old_focal
    edges = [(i-N/2)/FOCAL for i in range(N+1)]
    for j,(y,v) in enumerate(zip(edges,edges[1:])):
        for i,(x,u) in enumerate(zip(edges,edges[1:])):
            area = cell(x,u,y,v)
            full.append(area)
            border.append(area if min(i,j,N-1-i,N-1-j)<4 else 0.)
            l,r,b,t = max(-cx,x),min(cx,u),max(-cy,y),min(cy,v)
            core.append(cell(l,r,b,t) if l<r and b<t else 0.)
    require(min(full)>0 and abs(math.fsum(full)-4*corner(1/SCALE,1/SCALE))<1.e-11
            and abs(math.fsum(core)-4*corner(cx,cy))<1.e-11,'Invalid angular cells')
    return full,core,border


def draw(runner,programs,t):
    capture,off,on = programs
    u = camera(t)
    textures = motion.receiver_inputs(runner,capture,u,N,N)
    signature = sha256(runner.last_output.read_bytes()).hexdigest()
    optional = {k for k,_,_ in textures+u}-{'colortex0'}
    control = runner.render('Direct off',off,N,N,textures,u,optional=optional)
    reference = sha256(runner.last_output.read_bytes()).hexdigest()
    hdr = runner.render('Direct on',on,N,N,textures,u,optional=optional-{
        'colortex7','colortex8','depthtex0','shadowLightPosition','sunPosition'})
    require(bench.finite_image(hdr) and bench.finite_image(control)
            and all(p[3]==q[3]==.5 for a,b in zip(hdr,control) for p,q in zip(a,b)),
            'Invalid HDR or changed alpha')
    delta = [tuple(p[k]-q[k] for k in range(3)) for a,b in zip(hdr,control) for p,q in zip(a,b)]
    require(min(map(min,delta))>=0 and max(map(max,delta))>.01,'Invalid directional contribution')
    return delta,(signature,reference)


def metrics(delta,areas):
    def integrate(weight):
        return [math.fsum(v*a for v,a in zip(channel,weight)) for channel in zip(*delta)]
    full,core,border = [integrate(w) for w in areas]
    return dict(integral_rgb=full,core_rgb=core,border_rgb=border,
                sum_rgb=sum(full),sum_core=sum(core),sum_outer=sum(full)-sum(core),
                border_fraction=sum(border)/sum(full),core_fraction=sum(core)/sum(full),
                peak_red=max(p[0] for p in delta))


def compare(runner,trees):
    current = gpu.SHADERS
    vertex = crops.plane_vertex(runner)
    areas = weights()
    hashes,programs,rows = {},{},[]
    try:
        for label,tree in trees.items():
            hashes[label] = bind(tree)
            opts = dict(crops.OPTIONS,WATER_WAVE_SPEED=1)
            capture = vertex,runner.pair('gbuffers_water',opts)[1]
            programs[label] = (capture,*(runner.pair('composite1',dict(opts,WATER_CELESTIAL_GLINT=i))
                                          for i in (0,1)))
        for i in INDICES:
            t = (motion.TIMES[0]+200.*i/17)%200.
            row = dict(phase_index=i,phase_s=t,uniform_s=bench.f32(t))
            signatures = {}
            for label,pairs in programs.items():
                delta,signatures[label] = draw(runner,pairs,t)
                row[label] = metrics(delta,areas)
            require(signatures['baseline']==signatures['candidate'],'Surface or glint-off image changed')
            row['capture_sha256'],row['off_sha256'] = signatures['baseline']
            row['ratios'] = {k:row['candidate'][k]/row['baseline'][k] for k in
                             ('sum_rgb','sum_core','sum_outer','peak_red')}
            print(i,row['ratios'],flush=True)
            rows.append(row)
        for label,tree in trees.items():
            require(bind(tree)==hashes[label],'Shader source changed')
    finally:
        bind(current)
    summary = {}
    for label in trees:
        summary[label] = {k:mean(r[label][k] for r in rows) for k in
                          ('sum_rgb','sum_core','sum_outer','core_fraction','border_fraction','peak_red')}
    ratios = {k:summary['candidate'][k]/summary['baseline'][k] for k in ('sum_rgb','sum_core','sum_outer')}
    return dict(scope=__doc__,gl=runner.gl,pitch_and_light_deg=PITCH,cycle_s=200.,shader_sha256=hashes,
                size=[N,N],eye_m=motion.EYE,fov_xy_deg=[FOV,FOV],focal_px=FOCAL,
                pixel_area_sr_min_max=[min(areas[0]),max(areas[0])],
                view_sr=math.fsum(areas[0]),core_sr=math.fsum(areas[1]),border_sr=math.fsum(areas[2]),
                core='Central 64 x 120 footprint at 720 px high, 78 degree vertical FOV. Angular overlap with each new pixel, at the new sampling resolution.',
                border_width_px=4,off_and_surface_identical=True,summary=summary,ratios_of_means=ratios,rows=rows)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    target = args.report.resolve()
    require(not target.exists() and gpu.SHADERS not in target.parents,'Choose a fresh report outside shaders')
    with TemporaryDirectory(dir=target.parent,prefix='sun-energy-') as tmp:
        work = Path(tmp)
        trees = water_trees(work)
        with sequence(work,args.cxx) as runner:
            result = compare(runner,trees)
    result.update(revisions=REVISIONS,ok=True)
    with target.open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')


if __name__=='__main__':
    main()
