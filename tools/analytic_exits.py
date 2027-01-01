"""Six-wave exit records and a sloping water control on real raster depth."""
import math
from pathlib import Path

import render_water_diagonal as slope
from render_water_fft_gallery import read_field
from render_water_shore_breakup import bind
import validate_gpu as gpu
from validate_gpu import require, write_text
from validate_gpu_water_capture import WATER_TARGETS
from validate_gpu_water_underwater import finite_pool_scene
from validate_water_waves import f32


def _exits(runner, trees):
    # Looking up just past 45 degrees keeps the whole triangle in front
    # of the camera, with a grazing strip along the bottom of the crop.
    w,h = 64,48
    pool = finite_pool_scene(w,h,pitch=-45.5)
    up = pool['up']
    # Keep perspective W. A constant-W screen triangle would falsely look
    # inclined to the production test for a horizontal plane.
    src = slope.VERTEX.replace('void main() {', '''
uniform vec3 face;
uniform float blockHeight;
uniform int material;
out float waterInterfaceHeight;
void main() {
    waterInterfaceHeight = blockHeight;
''').replace('normalView = benchNormal;', 'normalView = face;').replace(
        'waterSurface = 1;', 'waterSurface = material;')
    vertex = runner.scratch/'analytic-exit.vert'
    write_text(vertex,src)
    common = {n:(n,k,v) for n,k,v in pool['uniforms']}
    common.update(benchEyeHeight=('benchEyeHeight','f1',(-1.,)), benchNormal=('benchNormal','f3',up),
                  viewWidth=('viewWidth','f1',(w,)), viewHeight=('viewHeight','f1',(h,)),
                  frameTimeCounter=('frameTimeCounter','f1',(17.,)), blendFunc=('blendFunc','i4',(770,771,1,771)))
    _,depth_fs = runner.pair('composite1',wrapper="""#version 330 compatibility
layout(location=0) out vec4 result;
void main(){ result=vec4(gl_FragCoord.z,0.,0.,1.); }
""")
    depth = runner.render('Analytic exit depth',(vertex,depth_fs),w,h,
                          uniforms=[common[n] for n in ('gbufferProjection','benchEyeHeight','benchNormal')])
    textures = [('gtexture',[[ (.25,.5,.75,.5) ]],'RGBA32F'),('lightmap',[[ (1.,)*4 ]],'RGBA32F')]
    options = dict(slope.OPTIONS,WATER_FLOW=0,WATER_WAVE_STRENGTH=.6,WATER_UNDERWATER=1,WATER_INTERACTIONS=0)
    grazing = set()
    for y,row in enumerate(pool['rays']):
        for x,ray in enumerate(row):
            facing = sum(a*b for a,b in zip(up,ray))
            require(facing>1e-5 and 0.<depth[y][x][0]<1. and depth[y][x][3]==1.,'Missing plane depth')
            if facing<=.03:
                grazing.add((x,y))
    require(0<len(grazing)<w*h,'Missing grazing or ordinary control')
    cases = [('up',up,.875,1),('reversed',tuple(-v for v in up),.875,1),
             ('bottom',tuple(-v for v in up),.015625,1),('glass',up,.875,0)]
    output,fields = {},{}
    for label,tree in trees.items():
        digest = bind(tree)
        _,fs = runner.pair('gbuffers_water',options)
        stats = {}
        for kind,face,height,material in cases:
            uniforms = list(common.values())+[('face','f3',face),('blockHeight','f1',(height,)),
                                               ('material','i1',(material,))]
            color = runner.render('Six-wave exit '+kind,(vertex,fs),w,h,textures,uniforms,
                                  optional=list(common),extra_targets=WATER_TARGETS,capture_all=True)
            surface,owner = [read_field(Path(str(runner.last_output)+'.slot'+str(i)),w,h) for i in (1,2)]
            valid = kind in ('up','reversed')
            perturbed = 0
            for y,row in enumerate(surface):
                for x,p in enumerate(row):
                    tag = owner[y][x]
                    require(color[y][x][3]==.5,'Native alpha changed')
                    if not valid:
                        require(tag==(1,0,0,0) and p==(0,0,0,0),'Invalid exit '+kind)
                        continue
                    require(p[3]==depth[y][x][0],'Exit depth changed')
                    drift = math.dist(p[:3],up)
                    if (x,y) in grazing:
                        require(tag==(f32(1/255),0.,0.,f32(4/255)) and drift<2e-6,
                                'Grazing tag, light or geometric normal changed')
                    else:
                        require(tag==(f32(1/255),0.,1.,f32(1/255)),'Wrong optical exit tag or light')
                        require(abs(math.hypot(*p[:3])-1)<2e-6 and drift<.3,'Bad exit normal')
                        perturbed += drift>1e-4
            if valid:
                require(perturbed>100,'Missing analytic waves')
                require(fields.setdefault(label,surface)==surface,'Top normal sign changed the wave field')
            stats[kind] = dict(grazing=len(grazing) if valid else 0,
                               optical=w*h-len(grazing) if valid else 0,perturbed=perturbed,
                               blocked=0 if valid else w*h)
        output[label] = dict(shader_sha256=digest,cases=stats)
    delta = [math.dist(a[:3],b[:3]) for row,col in zip(fields['baseline'],fields['candidate'])
             for a,b in zip(row,col)]
    changed = sum(d>1e-6 for d in delta)
    require(changed>100,'Six-wave exit comparison missed the changed filter')
    return dict(size=[w,h],pitch_deg=-45.5,options=options,changed_normals=changed,
                max_normal_distance=max(delta),**output)


def _incline(runner, trees):
    vertex = runner.scratch/'analytic-incline.vert'
    write_text(vertex,slope.VERTEX)
    uniforms = slope.bench.make_scene(90.,16,16)['uniforms']
    fields = {}
    for label,tree in trees.items():
        bind(tree)
        fields[label] = [slope.capture(runner,vertex,uniforms,.5,flow,slope.DIAGONAL,size=(96,54))[0]
                         for flow in (0,1)]
    maximum = 0.
    for old,new in zip(fields['baseline'],fields['candidate']):
        for row,col in zip(old,new):
            for a,b in zip(row,col):
                require(a[3]==b[3],'Incline depth changed')
                maximum = max(maximum,max(abs(x-y) for x,y in zip(a[:3],b[:3])))
    moving = sum(math.dist(a[:3],b[:3])>1e-4 for row,col in zip(*fields['candidate']) for a,b in zip(row,col))
    require(moving>100 and maximum<1e-6,'Inclined current inactive or changed')
    return dict(slope=slope.DIAGONAL,strength=slope.OPTIONS['WATER_WAVE_STRENGTH'],
                current_pixels=moving,max_normal_component_error=maximum,depth_exact=True)


def compare(runner,trees):
    """Use two shader directories and the shared GPU runner. Restore its active source."""
    require(set(trees)=={'baseline','candidate'},'Expected two shader trees')
    current = gpu.SHADERS
    try:
        return dict(exits=_exits(runner,trees),incline=_incline(runner,trees))
    finally:
        bind(current)
