"""Measure a one-row crop shift with the real water capture, resolve and final.

The camera and time stay fixed. The same ray lands in the opposite half of
a derivative quad. The two images are registered to the common 63 rows.
"""
from hashlib import sha256
import math
import struct

import render_water_diagonal as slope
import render_water_bench as bench
from render_water_shore_breakup import bind
from validate_gpu import require, write_text
from validate_gpu_water_transport import FORMATS


W,H = 256,64
HEIGHTS = (.25,.5,1.62,3.25)
OPTIONS = dict(slope.OPTIONS,WATER_FLOW=1,WATER_WAVE_STRENGTH=.6,WATER_CELESTIAL_GLINT=1,
               WATER_FOAM=0,WATER_IMPACT_RIPPLES=0,WATER_REFLECTED_CLOUDS=0,
               SHADOWS_ENABLED=False,WATER_REFLECTION_STRENGTH=0.)


def plane_vertex(runner):
    # Rotate the oversize triangle so its third vertex stays below the
    # horizon. Use the projection shift when solving for true clip W.
    vertex = slope.VERTEX.replace('benchNormal.y*gl_Vertex.y',
                     'benchNormal.y*(-gl_Vertex.y+gbufferProjection[2][1])').replace(
                     'vec4(gl_Vertex.xy','vec4(-gl_Vertex.xy')
    require('gbufferProjection[2][1]' in vertex and 'vec4(-gl_Vertex.xy' in vertex,
            'Update the perspective crop vertex hook')
    path = runner.scratch/'analytic-crop.vert'
    write_text(path,vertex)
    return path


def camera(base,eye,offset):
    projection = [list(row) for row in bench.perspective_matrix(70.,W/H,.05,256.)]
    projection[0][0] *= 720./H
    projection[1][1] *= 720./H
    projection[1][2] = -(1.+2.*(2+offset)/H)
    projection = [[bench.f32(x) for x in row] for row in projection]
    angle = math.radians(3.)
    light = (0.,math.sin(angle),-math.cos(angle))
    values = dict(gbufferProjection=bench.matrix_uniform(projection),
                  gbufferProjectionInverse=bench.matrix_uniform(bench.inverse_matrix(projection)),
                  cameraPositionInt=(0,64,0),cameraPositionFract=(0.,0.,0.),
                  benchEyeHeight=(eye,),viewWidth=(W,),viewHeight=(H,),
                  frameTimeCounter=(17.375,),sunPosition=light)
    return [(name,kind,values.get(name,val)) for name,kind,val in base]+[
        ('shadowLightPosition','f3',light),('moonPhase','i1',(0,))]


def capture(runner,pair,uniforms):
    textures = [('gtexture',[[(.15,.34,.42,.55)]],'RGBA32F'),('lightmap',[[(1.,)*4]],'RGBA32F')]
    textures.extend((n,[[(1.,0.,0.,0.)]],'R32F') for n in ('colortex5','colortex6','depthtex1'))
    return runner.render('Crop shift',pair,W,H,textures,uniforms,
                         optional=[name for name,_,_ in textures+uniforms],
                         extra_targets=((1,1,'RGBA32F'),(2,2,'RGBA8')), read_target=1)


def angles(images,eye):
    rows = []
    for j in range(H-1):
        distance = eye*360./(math.tan(math.radians(35.))*(H+1.5-j))
        if distance>128.: continue
        for i,(a,b) in enumerate(zip(images[0][j],images[1][j+1])):
            require(0.<a[3]<1. and 0.<b[3]<1. and abs(math.hypot(*a[:3])-1.)<.001 and
                    abs(math.hypot(*b[:3])-1.)<.001,'Missing water normal')
            angle = math.degrees(2*math.asin(math.dist(bench.unit(a[:3]),bench.unit(b[:3]))*.5))
            rows.append((angle,abs(a[3]-b[3]),i,j,distance))
    same = [row[0] for row in rows if row[1]==0]
    require(len(same)>500 and max(r[1] for r in rows)<2e-7,'Expected registered depths')
    return dict(eye_m=eye,pixels=len(rows),max_degrees=max(rows)[0],
                depth_delta=max(row[1] for row in rows),
                rms_degrees=math.sqrt(sum(r[0]**2 for r in rows)/len(rows)),
                identical_depth=len(same),peak_degrees_exact_depth=max(same))


def display(runner,resolve,final,surface,uniforms):
    # Constant dark scene, open sky behind water. Isolate the glint from
    # changes in the riverbed, screen reflections, shadows, fog and bloom.
    def flat(rgba):
        return [[rgba]*W]*H
    depth = [[(p[3],0.,0.,1.) for p in row] for row in surface]
    tex = dict(colortex7=surface,depthtex0=depth,colortex0=flat((.011,.029,.072,.5)),
               colortex8=flat((1/255.,0.,1.,0.)),colortex5=flat((0.,)*4),
               colortex9=flat((-1.,0.,0.,1.)),colortex6=flat((1.,0.,0.,1.)),
               depthtex1=flat((1.,0.,0.,1.)))
    textures = [(k,v,FORMATS[k]) for k,v in tex.items()]
    optional = {key for key,_,_ in textures+uniforms}
    optional -= {'colortex0','colortex7','colortex8','depthtex0','shadowLightPosition'}
    hdr = runner.render('Directional glint',resolve,W,H,textures,uniforms,optional=optional)
    frame = runner.render('Final glint',final,W,H,[('colortex0',hdr,'RGBA32F')])
    require(bench.finite_image(frame) and bench.finite_image(hdr) and
            all(p[3]==.5 for row in hdr for p in row),'Invalid glint readback')
    return frame


def gallery(runner,images,base,label,dest):
    resolve = runner.pair('composite1',OPTIONS)
    final = runner.pair('final',OPTIONS)
    panes,files = [],{}
    for offset,surface in enumerate(images):
        raw = display(runner,resolve,final,surface,camera(base,.5,offset))
        pane = bench.display_rows(raw[offset:offset+H-1])
        panes.append(pane)
        p = dest/('water-glint-'+label+'-'+str(offset)+'.png')
        bench.png(p,pane)
        files[p.name] = sha256(p.read_bytes()).hexdigest()
    steps = [[max(abs(a-b) for a,b in zip(s,t)) for s,t in zip(u,v)] for u,v in zip(*panes)]
    require(max(p[0] for row in panes[0] for p in row)>150,'Missing direct light')
    return dict(files=files,peak=max(map(max,steps)),changed=sum(v>0 for row in steps for v in row),
                over_eight=sum(v>8 for row in steps for v in row),
                row_peaks=list(map(max,steps)),row_totals=list(map(sum,steps)))


def compare(runner,trees,dest):
    base = bench.make_scene(0.,16,16)['uniforms']
    vertex = plane_vertex(runner)
    outputs = {}
    for label,tree in trees.items():
        digest = bind(tree)
        pair = vertex,runner.pair('gbuffers_water',OPTIONS)[1]
        stats = []
        depths = sha256()
        for eye in HEIGHTS:
            images = [capture(runner,pair,camera(base,eye,k)) for k in (0,1)]
            for image in images:
                for row in image:
                    depths.update(struct.pack('<'+str(W)+'f',*(p[3] for p in row)))
            stats.append(angles(images,eye))
            if eye==.5:
                light = gallery(runner,images,base,label,dest)
        outputs[label] = dict(shader_sha256=digest,depth_sha256=depths.hexdigest(),
                              stats=stats,display=light)
        print(label,[(v['rms_degrees'],v['peak_degrees_exact_depth'])for v in stats],
              light['peak'],light['changed'],light['over_eight'],flush=True)
    old,new = outputs['baseline'],outputs['candidate']
    require(old['depth_sha256']==new['depth_sha256'],'Changed surface depth')
    for a,b in zip(old['stats'],new['stats']):
        require(a['peak_degrees_exact_depth']>.1 and b['peak_degrees_exact_depth']<.001 and
                b['rms_degrees']<a['rms_degrees']*.05 and b['max_degrees']<.02,
                'Lost one-pixel stability at '+str(b['eye_m']))
    a,b = old['display'],new['display']
    require(a['peak']>16 and b['peak']<=4 and b['changed']<a['changed']*.25,
            'Expected stable registered sun glints')
    return dict(scope=__doc__,size=[W,H],light_altitude_deg=3.,**outputs)
