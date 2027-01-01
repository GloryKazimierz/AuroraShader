"""Follow moving analytic water through a fixed perspective highlight crop.

Twelve 30 Hz samples per light direction. Real water capture, composite1
and final run on a horizontal test plane over a plain linear background.
No bloom, shadows or SSR. This is a subsecond synthetic motion test, not
a measurement of Minecraft frame time.
"""
from hashlib import sha256
import math
from statistics import mean

import analytic_crops as crops
import render_water_bench as bench
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_transport import FORMATS


W, H = 96, 144
TIMES = tuple(17.375 + i/30 for i in range(12))
ANGLES = (15, 25)
EYE = 1.8
FOV = 78.


def camera(pitch, seconds, row_shift, light_altitude=None):
    base = bench.make_scene(pitch,16,16)['uniforms']
    p = [list(row) for row in bench.perspective_matrix(FOV,W/H,.05,256.)]
    p[0][0] *= 720./H
    p[1][1] *= 720./H
    p[1][2] = -2.*row_shift/H
    p = [[bench.f32(q) for q in row] for row in p]
    # By default the center ray mirrors the sun. For the low sun timing
    # control, tilt the camera farther down to keep the horizon off the crop.
    angle = math.radians(pitch + (pitch if light_altitude is None else light_altitude))
    light = (0.,math.sin(angle),-math.cos(angle))
    changes = dict(gbufferProjection=bench.matrix_uniform(p),
                   gbufferProjectionInverse=bench.matrix_uniform(bench.inverse_matrix(p)),
                   cameraPositionInt=(0,65,9),cameraPositionFract=(0.,.8,0.),
                   benchEyeHeight=(EYE,),viewWidth=(W,),viewHeight=(H,),
                   frameTimeCounter=(seconds,),sunPosition=light)
    return [(name,kind,changes.get(name,val)) for name,kind,val in base]+[
        ('shadowLightPosition','f3',light),('moonPhase','i1',(0,))]


def programs(runner,vertex,speed):
    config = dict(crops.OPTIONS,WATER_WAVE_SPEED=speed)
    return ((vertex,runner.pair('gbuffers_water',config)[1]),
            runner.pair('composite1',config),runner.pair('final',config))


def receiver_inputs(runner,capture,u,width,height):
    """Capture water over a constant background for display and linear tests."""
    inputs = [('gtexture',[[(.15,.34,.42,.55)]],'RGBA32F'),('lightmap',[[(1.,)*4]],'RGBA32F')]
    inputs.extend((n,[[(1.,0.,0.,0.)]],'R32F') for n in ('colortex5','colortex6','depthtex1'))
    surface = runner.render('Motion capture',capture,width,height,inputs,u,
                            optional={k for k,_,_ in inputs+u},
                            extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')),read_target=1)
    require(all(0.<p[3]<1. and abs(math.hypot(*p[:3])-1.)<.001
                for row in surface for p in row),'Missing water plane')
    def flat(rgba):
        return [[rgba]*width]*height
    depth = [[(p[3],0.,0.,1.) for p in row] for row in surface]
    images = dict(colortex7=surface,depthtex0=depth,colortex0=flat((.011,.029,.072,.5)),
                  colortex8=flat((1/255.,0.,1.,0.)),colortex5=flat((0.,)*4),
                  colortex9=flat((-1.,0.,0.,1.)),colortex6=flat((1.,0.,0.,1.)),
                  depthtex1=flat((1.,0.,0.,1.)))
    textures = [(n,img,FORMATS[n]) for n,img in images.items()]
    return textures


def draw(runner,pairs,pitch,seconds,shift=0,light_altitude=None):
    capture,resolve,final = pairs
    u = camera(pitch,seconds,shift,light_altitude)
    textures = receiver_inputs(runner,capture,u,W,H)
    optional = {k for k,_,_ in textures+u}
    optional -= {'colortex0','colortex7','colortex8','depthtex0','shadowLightPosition'}
    hdr = runner.render('Motion glint',resolve,W,H,textures,u,optional=optional)
    frame = runner.render('Motion display',final,W,H,[('colortex0',hdr,'RGBA32F')])
    require(bench.finite_image(frame) and bench.finite_image(hdr)
            and all(p[3]==.5 for row in hdr for p in row),'Invalid glint readback')
    return bench.display_rows(frame)


def stats(frames):
    # Fixed 64 x 120 central crop. Measure vertical crest detail by the
    # difference from the mean four pixels on either side. An affine
    # brightness ramp gives zero. All values are display red in 8-bit codes.
    def band(img):
        return [p[0] for row in img[12:-12] for p in row[16:-16]]
    planes = list(map(band,frames))
    crest = [abs(row[x][0]-.5*(img[y-4][x][0]+img[y+4][x][0]))
             for img in frames for y,row in enumerate(img) if 12<=y<H-12
             for x in range(16,W-16)]
    steps = [abs(x-y) for a,b in zip(planes,planes[1:]) for x,y in zip(a,b)]
    curvature = [abs(x-2*y+z) for a,b,c in zip(planes,planes[1:],planes[2:])
                 for x,y,z in zip(a,b,c)]
    def summary(values):
        return dict(mean=mean(values),rms=math.sqrt(mean(x*x for x in values)),
                    p99=sorted(values)[int(.99*len(values))],peak=max(values))
    clipped = [p.count(255)/len(p) for p in planes]
    require(min(max(p) for p in planes)>160 and max(steps)>0,'No moving glint')
    return dict(crest=summary(crest),step=summary(steps),second_difference=summary(curvature),
                clipped_mean=mean(clipped),clipped_per_frame=clipped,
                mean_red=mean(mean(p) for p in planes))


def compare(runner,trees,dest,angles=ANGLES):
    current = gpu.SHADERS
    vertex = crops.plane_vertex(runner)
    output = {}
    try:
        for name,tree in trees.items():
            digest = bind(tree)
            moving = programs(runner,vertex,1)
            still = programs(runner,vertex,0)
            runs = {}
            for angle in angles:
                images = [draw(runner,moving,angle,t) for t in TIMES]
                metrics = stats(images)
                frozen = [draw(runner,still,angle,t) for t in (TIMES[0],TIMES[-1])]
                require(frozen[0]==frozen[1],'Static wave speed changed the glint')
                shifted = draw(runner,moving,angle,TIMES[0],1)
                # display_rows reverses the GL image. Discard the first
                # display row of the original and last row of the shifted one.
                delta = [max(abs(x-y) for x,y in zip(p,q)) for a,b in zip(images[0][1:],shifted[:-1])
                         for p,q in zip(a,b)]
                metrics.update(shift_peak=max(delta),shift_over_eight=sum(x>8 for x in delta),
                               shift_changed=sum(x>0 for x in delta),frozen_exact=True)
                strip = [sum((img[y] for img in images),[]) for y in range(H)]
                path = dest/f'solar-motion-{name}-{angle}.png'
                bench.png(path,strip)
                metrics.update(file=path.name,sha256=sha256(path.read_bytes()).hexdigest())
                runs[str(angle)] = metrics
                print(name,angle,metrics['crest']['mean'],metrics['clipped_mean'],
                      metrics['step']['peak'],metrics['shift_peak'],flush=True)
            require(bind(tree)==digest,'Shader input changed during motion test')
            output[name] = dict(shader_sha256=digest,angles=runs)
    finally:
        bind(current)
    return dict(scope=__doc__,size=[W,H],fov_y=FOV,full_height=720,eye_m=EYE,times_s=TIMES,
                display_region_xywh=[16,12,W-32,H-24],gl=runner.gl,**output)
