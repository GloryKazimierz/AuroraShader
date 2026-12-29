"""Underwater views of clear sky. Production GLSL on authored OpenGL attachments.
No Minecraft capture, frame-time estimate or Iris scheduling inference.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_clip_edge import NATIVE, OPTIONS, _pool
from validate_gpu_water_planar import prepare_tiles
from validate_gpu_water_sky_capture import sky_capture_tests
from validate_gpu_water_transport import FORMATS, analytical_transport, render_resolve, smooth
from validate_water_depth import inverse_matrix, perspective_matrix
from validate_water_waves import f32


WINDOW = dict(OPTIONS, SKY_STYLE=1, SKY_BLEND=1.0, CELESTIAL_GLOW=0,
              WATER_AURORA_REFLECTION=0, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
DAY = (.44, .68, .97)
ETA = 1.333


def set_uniform(scene, name, values):
    scene['uniforms'] = [(n,k,values if n==name else v) for n,k,v in scene['uniforms']]


def opening(w=96, h=64, immersion=1., fov=90.):
    scene = _pool(.05, immersion)
    projection = tuple(tuple(map(f32,row)) for row in perspective_matrix(fov,w/h,.05,128.))
    set_uniform(scene,'gbufferProjection',matrix_uniform(projection))
    set_uniform(scene,'gbufferProjectionInverse',matrix_uniform(inverse_matrix(projection)))
    scene['uniforms'].extend([('skyColor','f3',DAY), ('moonPosition','f3',(.2,.9,-.4)),
                              ('moonPhase','i1',(2,)), ('frameTimeCounter','f1',(32.,))])
    original = scene['textures']
    clear = dict(colortex5=(0.,)*4, colortex6=(1.,0.,0.,1.), depthtex1=(1.,0.,0.,1.),
                 colortex9=(-2.,0.,0.,1.))
    scene.update(width=w, height=h, up=(0.,0.,-1.),
                 textures={key:[[clear.get(key,rows[0][0])]*w for _ in range(h)]
                           for key,rows in original.items()})
    return scene


def expected(x, y, w, h, immersion=1., fov=90.):
    # Double-precision Snell angles for an upward camera. Compare every pixel,
    # including rays past the critical angle and air rays outside the viewport.
    dx, dy = x+.5-w*.5, y+.5-h*.5
    slope = 2.*math.tan(math.radians(.5*fov))*math.hypot(dx,dy)/h
    incident = math.atan(slope)
    if ETA*math.sin(incident) >= 1.:
        return NATIVE, 'tir'
    transmitted = math.asin(ETA*math.sin(incident))
    scale = math.tan(transmitted)/slope if slope else ETA
    edge = min(w*.5-abs(dx*scale), h*.5-abs(dy*scale))
    if edge <= 0.:
        return NATIVE, 'outside'
    span = max(abs(dx),abs(dy))*(scale-1.)
    fade = smooth(0.,8.,edge)*(1.-smooth(384.,512.,span))*smooth(.05,.0675,immersion)
    def linear(c):
        return ((c+.055)/1.055)**2.4
    t = (1.-math.cos(transmitted))**3
    rgb = [((1.-t)*linear(a)+t*linear(b))*(1.-.22*t*t)+.22*t*t*linear(c)
           for a,b,c in zip((.12,.38,.82),(.53,.75,.95),DAY)]
    water = analytical_transport([v*ETA**2 for v in rgb],0.,immersion/math.cos(incident),0.,0.,1.,(0.,)*3)
    return tuple(a+(b-a)*fade for a,b in zip(NATIVE,water))+(NATIVE[3],), 'sky'


def check_plane(runner,w,h,depth=1.,fov=90.):
    scene = opening(w,h,depth,fov)
    raw = render_resolve(runner,scene,WINDOW,label='clear sky')
    counts = dict(tir=0,outside=0,sky=0)
    peak, worst = 0., None
    for y,row in enumerate(raw):
        for x,value in enumerate(row):
            ref,kind = expected(x,y,w,h,depth,fov)
            counts[kind] += 1
            require(value[3]==NATIVE[3] and all(map(math.isfinite,value)), 'Invalid radiance or alpha')
            if kind!='sky':
                require(value==NATIVE, 'Forbidden air ray')
            err = max(abs(a-b) for a,b in zip(ref,value))
            if err>peak:
                peak,worst=err,(x,y,value,ref)
    require(peak < .0002, f'Angular reference {peak} at {worst}')
    return dict(size=[w,h],depth_m=depth,vertical_fov=fov,max_error=peak,**counts)


def override_tiles(runner,scene,bounds):
    inputs = dict(scene['textures'],colortex11=bounds)
    uniforms = scene['uniforms']
    return runner.render('custom bounds',runner.pair('composite1',WINDOW),scene['width'],scene['height'],
                         [(k,v,FORMATS[k]) for k,v in inputs.items()],uniforms,
                         optional=list(inputs)+[u[0] for u in uniforms])


def corner_tests(runner):
    # Exercise just the actual grid walk at exact tile crossings. A mock
    # witness rejects one integer cell. No synthetic clipping or sky shading.
    source = (gpu.SHADERS/'lib/water_sky_transmission.glsl').read_text(encoding='utf8')
    walk = source[source.index('bool waterSkyCorridor'):source.index('// Rebuild air-side')]
    fragment = """#version 330 compatibility
#define WATER_REFLECTION_STEPS 64
uniform sampler2D rays, obstacles, colortex11;
ivec2 blocker;
bool waterSkyWitness(ivec2 pixel, ivec2 size, vec3 up, out float height) {
    height=1.0;
    return any(notEqual(pixel,blocker));
}
""" + walk + """
layout(location=0) out vec4 color;
void main() {
    ivec2 p=ivec2(gl_FragCoord.xy);
    vec4 ray=texelFetch(rays,p,0);
    blocker=ivec2(texelFetch(obstacles,p,0).xy);
    bool clear=waterSkyCorridor(ivec2(ray.xy),ray.zw,ivec2(1040),vec3(0,1,0),1.0);
    color=vec4(float(clear),0.0,0.0,1.0);
}
"""
    tests = [((4,20,24.5,.5), (8,17), True), ((4,20,24.5,.5), (8,16), False),
             ((1004,1002,1024.5,1022.49993896484375), (1008,1005), False),
             ((1004,1002,1024.5,1022.5), (1008,1005), True)]
    # Exchange X and Y. Exact-corner contacts have no positive path length.
    tests += [((y,x,b,a),(j,i),ok) for (x,y,a,b),(i,j),ok in tests]
    bounds = [[(1.,1.,1.,-1.)]*130 for _ in range(130)]
    for ray,(i,j),ok in tests:
        bounds[j//8][i//8] = (1.,-1.,1.,-1.)
    result = runner.render('tile corners',runner.pair('composite1',wrapper=fragment),len(tests),1,
                           [('rays',[[r for r,p,ok in tests]],'RGBA32F'),
                            ('obstacles',[[p+(0.,0.) for r,p,ok in tests]],'RGBA32F'),
                            ('colortex11',bounds,'RGBA32F')])
    flags = [p[0] for p in result[0]]
    require(flags==[float(ok) for r,p,ok in tests], f'Grid crossing mismatch {flags}')
    return dict(cases=len(tests), clear=flags)


def occlusion_tests(runner):
    # Snell geometry from (59.5,45.5) to (65.57,52.63), reaching one tile
    # further than a receiver just four metres above the water.
    scene = opening()
    clear = render_resolve(runner,scene,WINDOW)
    sample = clear[45][59]
    require(sample!=NATIVE, 'No reference transmission')
    bounds = prepare_tiles(runner,scene,WINDOW)['colortex11']
    require(all(abs(p[0]-1.)<1e-5 and abs(p[1]-1.)<1e-5 and p[2:]==(1.,-1.)
                for row in bounds for p in row),'Uncertified clear tile')
    invalid = (1e20,-1e20,1e20,-1e20)
    require(override_tiles(runner,scene,[[invalid]*12 for _ in range(8)])==clear,
            'Exact pixel walk changed the clear view')
    require(override_tiles(runner,scene,[[invalid]])[45][59]==NATIVE, 'Invalid tile dimensions')
    require(render_resolve(runner,scene,dict(WINDOW,WATER_REFRACTION=1))==clear,
            'Planar optics and window differ below water')
    controls = {}
    for name,x,y,attachment,value in (
        ('no background',59,45,'colortex9',(-1.,0.,0.,1.)),
        ('far endpoint',65,52,'colortex9',(-1.,0.,0.,1.)),
        ('hidden segment',62,49,'colortex9',(-1.,0.,0.,1.)),
        ('other water level',62,49,'level',None),
        ('foreground hand',62,49,'depthtex0',(.2,0.,0.,1.)),
        ('unrecorded roof',62,49,'depthtex1',(.9,0.,0.,1.)),
        ('second interface',62,49,'colortex8',(2./255.,0.,1.,2./255.)),
        ('stored color',62,49,'colortex5',(.25,.5,.5,1.)),
        ('stored depth',62,49,'colortex6',(.95,0.,0.,1.)),
        ('cave',59,45,'colortex8',(1./255.,0.,.1,1./255.)),
        ('adjacent opening',58,49,'colortex9',(-1.,0.,0.,1.))):
        data = opening()
        t = data['textures']
        if attachment=='level':
            depth = t['colortex7'][y][x][3]-.02
            t['colortex7'][y][x] = data['up']+(depth,)
            t['depthtex0'][y][x] = (depth,0.,0.,1.)
        else:
            t[attachment][y][x] = value
        result = render_resolve(runner,data,WINDOW,label=name)[45][59]
        expected_color = sample if name=='adjacent opening' else NATIVE
        require(result==expected_color,f'{name}: {result} instead of {expected_color}')
        controls[name] = 'sky' if result==sample else 'native'
    for key,value in [('blindness',(.1,)),('darknessFactor',(.1,)),('hasCeiling',(1,)),
                      ('hasSkylight',(0,)),('isEyeInWater',(0,))]:
        data = opening()
        set_uniform(data,key,value)
        result = render_resolve(runner,data,WINDOW,label=key)
        require(all(p==NATIVE for row in result for p in row),'Bypass '+key)
        controls[key]='native'
    for key in ('WATER_SCREEN_REFLECTIONS','WATER_UNDERWATER','SKY_STYLE','SKY_BLEND'):
        frame = render_resolve(runner,scene,dict(WINDOW,**{key:0.0 if key=='SKY_BLEND' else 0}))
        require(all(p==NATIVE for row in frame for p in row),'Disabled '+key)
        controls[key]='native'
    set_uniform(scene,'fogColor',(1.,.1,.1))
    require(render_resolve(runner,scene,WINDOW)==clear,'Double applied underwater fog')
    return dict(controls=controls, exact_walk=True, planar_parity=True, fog_invariant=True)


def existing_paths(runner,old,tree):
    from validate_gpu_water_underwater import finite_pool_scene
    controls = {}
    for label,data in [('plain sky without marker',opening()), ('opaque',_pool(.05,1.)),
                       ('grazing',finite_pool_scene(pitch=-5.,eye_height=-.04))]:
        if label.startswith('plain'):
            for row in data['textures']['colortex9']:
                row[:] = [(-1.,0.,0.,1.)]*len(row)
        frames = []
        for shaders in (old,tree):
            bind(shaders)
            options = dict(WINDOW,WATER_REFLECTION_STRENGTH=1.,WATER_REFLECTION_STEPS=128)
            if shaders==old:
                # This revision did not schedule composite for these options.
                uniforms = data['uniforms']
                fields = [(k,v,FORMATS[k]) for k,v in data['textures'].items()]
                frames.append(runner.render('archived path',runner.pair('composite1',dict(options,FOG_ENABLED=0)),
                                             data['width'],data['height'],fields,uniforms,
                                             optional=list(data['textures'])+[n for n,k,v in uniforms]))
            else:
                frames.append(render_resolve(runner,data,options))
        recovered = []
        if label=='grazing':
            # The next revision shortens the TIR offset only inside the near
            # guard. Preserve the original control and check every difference.
            from validate_gpu_water_internal_edge import verify
            recovered = verify(data,*frames)
            require(len(recovered)==82 and {y for x,y in recovered}=={54},
                    'Unexpected shape of the recovered reflection')
        else:
            require(frames[0]==frames[1],'Changed original '+label)
        changed = sum(a!=b for x,y in zip(frames[1],data['textures']['colortex0']) for a,b in zip(x,y))
        require((changed==0)==label.startswith('plain'),f'{label} coverage {changed}')
        controls[label] = dict(identical=frames[0]==frames[1], resolved_pixels=changed,
                               recovered_internal=len(recovered))
    return controls


def tests(runner,old,tree):
    old_digest = bind(old)
    digest = bind(tree)
    require(old_digest!=digest, 'Need two shader trees')
    controls = existing_paths(runner,old,tree)
    print('Existing paths',controls,flush=True)
    capture = sky_capture_tests(runner)
    corners = corner_tests(runner)
    print('Corners',corners,flush=True)
    blockers = occlusion_tests(runner)
    print('Obstructions',blockers,flush=True)
    checks = []
    for dims in ((96,64),(65,49),(96,64,.05875),(640,360,1.,70.),(1536,96,1.,11.)):
        checks.append(check_plane(runner,*dims))
        print(checks[-1],flush=True)
    return dict(reference=old_digest,shader_sha256=digest,graphics=runner.gl,
                scene_controls=controls,capture=capture,corners=corners,occlusion=blockers,planes=checks)


def render_opening(runner, mode, rippled, width=704, height=448):
    # Only the normals are authored waves. This isolates the change in the
    # incoming air ray from any displacement, shoreline, lighting or FFT change.
    scene = opening(width,height,immersion=1.35,fov=126.)
    night = mode in ('night','plain','rain')
    sun = (-.975,.215,-.05) if mode=='dusk' else ((0.,0.,1.) if night else (.63,.43,-.64))
    set_uniform(scene,'sunPosition',sun)
    set_uniform(scene,'skyColor',(.04,.065,.16) if night else DAY)
    set_uniform(scene,'rainStrength',(1. if mode=='rain' else 0.,))
    model = ((-1.,0.,0.,0.),(0.,0.,-1.,0.),(0.,-1.,0.,0.),(0.,0.,0.,1.))
    set_uniform(scene,'gbufferModelViewInverse',matrix_uniform(model))
    t = scene['textures']
    for y in range(height):
        for x in range(width):
            t['colortex0'][y][x] = (.002,.012,.031,1.) if night else (.009,.057,.095,1.)
            if rippled:
                u,v = (x+.5-width*.5)/height,(y+.5-height*.5)/height
                a = .10*math.cos(35.*u+23.*v)+.035*math.sin(175.*v-90.*u)
                b = .13*math.sin(76.*v-26.*u)+.055*math.cos(142.*u+266.*v)
                norm = math.sqrt(1.+a*a+b*b)
                t['colortex7'][y][x] = (a/norm,b/norm,-1./norm,t['colortex7'][y][x][3])
    options = dict(WINDOW,CELESTIAL_GLOW=1,WATER_AURORA_REFLECTION=int(mode!='plain'))
    raw = render_resolve(runner,scene,options,label=mode)
    image = runner.render('Display',runner.pair('final'),width,height,[('colortex0',raw,'RGBA32F')])
    require(bench.finite_image(raw) and bench.finite_image(image),'Invalid sky light')
    require(all(p[3]==1. for row in raw for p in row),'Invalid window alpha')
    return bench.display_rows(image),raw


def gallery(runner,path):
    ink,light,dim = (228,244,251),(103,232,213),(165,195,208)
    latin,zh = 'Segoe UI','Microsoft YaHei UI'
    labels = [(26,20,16,600,light,'A U R O R A    /    W A T E R    L A B',latin),
              (26,50,31,600,ink,'Looking up through water',latin),
              (800,53,24,500,ink,'从水下看向天空',zh),
              (26,637,16,400,dim,'OpenGL   /   126° vertical   /   1.35 m below the surface',latin),
              (749,636,16,400,dim,'合成测试画面，非游戏截图',zh)]
    cols = [('day','Daylight','日光'),('dusk','Afterglow','暮色'),('night','Aurora','极光')]
    for i,(_,en,cn) in enumerate(cols):
        x = 26+332*i
        labels += [(x,104,21,600,ink,en,latin),(x+253,106,18,400,light,cn,zh)]
    labels += [(26,359,17,400,dim,'Calm surface    /    平静水面',zh),
               (26,598,17,400,dim,'Same sky, rippled normals    /    同一片天空，加入波纹',zh)]
    canvas = typeset(1032,680,labels,(7,20,34))
    stats = {}
    for i,(name,en,cn) in enumerate(cols):
        frames = []
        for waves,top in ((False,140),(True,388)):
            image,raw = render_opening(runner,name,waves)
            # Identical central crops, no image-space correction.
            for y,row in enumerate(image[122:326]):
                start = (26+332*i)*3
                canvas[top+y][start:start+316*3] = bytes(c for p in row[194:510] for c in p)
            frames.append(image)
        changed = sum(a!=b for x,y in zip(*frames) for a,b in zip(x,y))
        require(changed>5000,'Normals do not affect '+name)
        stats[name] = changed
    _,plain = render_opening(runner,'plain',True)
    _,rain = render_opening(runner,'rain',True)
    delta = [a[1]-b[1] for x,y in zip(raw,plain) for a,b in zip(x,y)]
    require(min(delta)>-1e-5 and max(delta)>.1,'No measured green ribbon')
    require(rain!=raw,'Missing rain response')
    bench.png(path,[[tuple(row[x:x+3]) for x in range(0,len(row),3)] for row in canvas])
    return dict(sha256=sha256(path.read_bytes()).hexdigest(),changed_by_normal=stats,
                max_green_added=max(delta),covered_green=sum(v>.01 for v in delta),
                scope='Central crops of a 126 degree vertical test camera. Same exit positions with flat or analytical normals. '
                      'Composite tiles, underwater resolve and final. No simulated wave displacement.')


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',required=True,type=Path)
    parser.add_argument('--report',required=True,type=Path)
    parser.add_argument('--plate',required=True,type=Path)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    tree = gpu.SHADERS
    digest = gpu.shader_digest()
    require(all(not p.exists() and tree not in p.resolve().parents for p in (args.report,args.plate)),
            'Choose fresh outputs outside the pack')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-window-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            report = tests(runner,args.baseline,tree)
            report['gallery'] = gallery(runner,args.plate)
    require(gpu.shader_digest()==report['shader_sha256']==digest,'Shader change during checks')
    report.update(ok=True,scope=__doc__)
    with args.report.open('x',encoding='utf8',newline='\n') as output:
        output.write(json.dumps(report,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
