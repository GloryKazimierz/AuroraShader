"""Measure grazing-angle water over a flat shelf, steps and a reflected window.

Synthetic driver draws. A small viewport uses the centre pixel spacing of a
70 degree vertical camera. No Iris scheduling, gameplay or frame-rate claim.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import tempfile

import render_water_ray_budget as windows
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_transport import render_resolve, slab_scene, smooth
from validate_water_depth import inverse_matrix, perspective_matrix
from validate_water_waves import f32


def fixture(lines, eye, depth, pitch, wall=False, controls=False):
    w,h = (320,144) if wall else (61,33)
    focal = .5*lines/math.tan(math.radians(35.))
    fov = math.degrees(2*math.atan(.5*h/focal))
    projection = perspective_matrix(fov,w/h,.05,128.)
    angle = math.radians(pitch)
    c,s = math.cos(angle),math.sin(angle)
    up = (0.,c,s)
    model = ((1.,0.,0.,0.),(0.,c,s,0.),(0.,-s,c,0.),(0.,0.,0.,1.))
    values = dict(gbufferProjection=matrix_uniform(projection),
                  gbufferProjectionInverse=matrix_uniform(inverse_matrix(projection)),
                  gbufferModelViewInverse=matrix_uniform(model),
                  upPosition=up, sunPosition=up, shadowLightPosition=up)
    uniforms = [(k,t,values.get(k,v)) for k,t,v in slab_scene()['uniforms']]
    textures = {k:[] for k in ('colortex0','colortex5','colortex6','colortex7',
                                 'colortex8','colortex9','depthtex0','depthtex1')}

    def z(t):
        require(.05 < t < 128.,'Outside test frustum')
        return f32(.5+.5*(projection[2][3]/t-projection[2][2]))

    for j in range(h):
        rows = {k:[] for k in textures}
        y = j+.5-h*.5
        slope = s-y*c/focal
        for i in range(w):
            x = i+.5-w*.5
            # Wall fixtures look horizontally. Lab fixtures tilt the camera and
            # use a black bed with unit native red to expose 1 - confidence.
            surface = eye/slope if slope>0. else math.inf
            bed = (eye+depth)/slope if slope>0. else math.inf
            wet = surface<30. if wall else bed<128.
            if wall:
                require(pitch==0.,'Wall camera')
                bed = min(bed,30.)
                mural = windows.wall(x,y+eye*focal/30.-32.)
                rgb = mural if bed==30. else (.008,.045,.066)
                native = (.018,.072,.105,.5) if wet else rgb+(1.,)
            else:
                if not wet:
                    bed = 120.
                rgb,native = (0.,0.,0.),(1.,0.,0.,.5)
            if controls:
                # Change exactly one neighbor on each arm of four crosses.
                for column,(dx,dy) in enumerate(((-1,0),(1,0),(0,-1),(0,1))):
                    if (i,j)==(5+6*column+dx,h//2+dy):
                        bed += (.0625 if column%2 else -.0625)/slope
            front,back = z(surface) if wet else z(bed),z(bed)
            rows['colortex0'].append(tuple(map(f32,native)))
            rows['colortex5'].append(rgb+(1.,))
            rows['colortex6'].append((back,0.,0.,1.))
            rows['colortex7'].append(up+(front,) if wet else (0.,)*4)
            rows['colortex8'].append((1./255.,0.,1.,0.) if wet else (0.,)*4)
            rows['colortex9'].append((.5,0.,0.,1.))
            rows['depthtex0'].append((front,0.,0.,1.))
            rows['depthtex1'].append((back,0.,0.,1.))
        for k in rows:
            textures[k].append(rows[k])
    if controls:
        mid = h//2
        textures['colortex8'][mid][29] = (1.,0.,1.,0.)
        textures['colortex8'][mid][35] = (2./255.,0.,1.,0.)
        textures['depthtex0'][mid][41] = (.5,0.,0.,1.)
        textures['colortex5'][mid+1][47] = (0.,0.,0.,0.)
        textures['depthtex1'][mid-1][53] = (.5,0.,0.,1.)
    return dict(width=w,height=h,textures=textures,uniforms=uniforms)


def sweep(runner):
    rows = []
    for eye,depth in ((2.,.1),(4.,.89)):
        for lines in (720,1080,2160):
            angle = 5.
            scene = fixture(lines,eye,depth,angle)
            frame = render_resolve(runner,scene)
            measured = 1.-frame[16][30][0]
            target = smooth(.03,.12,math.sin(math.radians(angle)))
            require(windows.bench.finite_image(frame),'Non-finite test')
            rows.append(dict(lines=lines,eye_m=eye,depth_m=depth,pitch=angle,
                             expected=target,measured=measured))
    return rows


def waterline(runner, tree, label):
    digest = bind(tree)
    rows = sweep(runner)
    probe = render_resolve(runner,fixture(720,2.,.1,5.,controls=True))[16]
    rejected = [probe[i][0] for i in range(5,54,6)]
    require(rejected==[1.]*9,'Step, overlay, layer, nearer depth or invalid neighbor leaked')
    for eye,depth,pitch in ((4.,.1,3.),(2.,.1,1.5),(2.,.1,15.)):
        # Very sparse, below the grazing cutoff, and outside the grazing band.
        image = render_resolve(runner,fixture(720,eye,depth,pitch))
        rows.append(dict(eye_m=eye,depth_m=depth,pitch=pitch,measured=1.-image[16][30][0]))

    scene = fixture(720,2.,.1,0.,wall=True)
    settings = windows.OPTIONS.copy()
    baseline = render_resolve(runner,scene,dict(settings,WATER_SCREEN_REFLECTIONS=0))
    image = render_resolve(runner,scene,settings)
    frame = runner.render(label,runner.pair('final',settings),320,144,[('colortex0',image,'RGBA32F')])
    require(all(windows.bench.finite_image(x) for x in (image,baseline,frame)),'Non-finite window')
    native = scene['textures']['colortex0']
    require(all(p[3]==q[3] for row,src in zip(image,native) for p,q in zip(row,src)),'Alpha changed')
    require(all(image[y]==native[y] for y in range(38,144)),'Opaque wall changed')
    # Select only the interval 42.5 to 46.5 px below the horizon. On this
    # 10 cm shelf the original discontinuity test can lose a reflected row.
    patch = [image[y][x][0]-baseline[y][x][0] for y in range(25,30) for x in range(8,312)]
    return dict(digest=digest,rows=rows,controls=rejected,band_samples=len(patch),
                reflection_count=sum(abs(x)>1.e-5 for x in patch),
                reflected_red_mean=sum(patch)/len(patch)),windows.bench.display_rows(frame)


def plate(path,frames):
    width = 684
    paper = (12,21,33)
    title = (226,236,248)
    labels = [(16,10,18,600,title,'AuroraShader     /     Looking across the shallows','Segoe UI'),
              (16,40,14,500,title,'Before','Segoe UI'),
              (348,40,14,500,(108,233,221),'With a level bed check','Segoe UI'),
              (16,222,13,400,(166,187,205),'10 cm water depth     /     2 m eye height     /     Synthetic OpenGL scene','Segoe UI')]
    canvas = windows.typeset(width,250,labels,paper)
    sheet = [[tuple(row[x:x+3]) for x in range(0,3*width,3)] for row in canvas]
    for index,frame in enumerate(frames):
        for y,row in enumerate(frame):
            left = 16+332*index
            sheet[65+y][left:left+320] = row
    windows.bench.png(path,sheet)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--plate',type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    require(not args.report.exists() and (not args.plate or not args.plate.exists()),'Use fresh outputs')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-level-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            old,first = waterline(runner,args.baseline,'before')
            new,second = waterline(runner,args.shaders,'after')
            data = dict(scope=__doc__,graphics=runner.gl,baseline_sha256=old['digest'],
                        shader_sha256=new['digest'],before=old,after=new)
    for result in (old,new):
        print(result,flush=True)
    require(old['digest']!=new['digest'] and old['rows'][0]['measured']==0.,'Missing baseline loss')
    require(all(abs(r['measured']-r['expected'])<.0002 for r in new['rows'][:6]),'Level plane failed')
    require(old['rows'][6:]==new['rows'][6:],'Sparse, tangent or steep paths changed')
    require(new['reflection_count']>old['reflection_count']+500 and
            new['reflected_red_mean']>old['reflected_red_mean']+.01,'No reflected windows recovered')
    if args.plate:
        plate(args.plate,[first,second])
    args.report.write_text(json.dumps(dict(data,ok=True),indent=2,allow_nan=False)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
