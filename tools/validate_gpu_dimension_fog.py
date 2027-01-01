"""Native OpenGL comparison of End and unskylit fog on opaque and late draws.

A fixed perspective fixture uses deferred's real MRTs and gbuffers_weather's
fragment stage with synthetic geometry. No in-game dimension switch or
Minecraft blend scheduling is implied by these source-color measurements.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_snapshot import TARGETS
from validate_foliage import IDENTITY4, f32
from validate_iris_water_patch import archived_tree
from validate_water_depth import inverse_matrix, perspective_matrix, reconstruct_view


W,H = 11,7
INV = tuple(tuple(map(f32,row)) for row in inverse_matrix(perspective_matrix(70.,W/H,1.,512.)))
FOG = ((.2,.1,.32),(.6,.19,.08))
BASE = (.25,.375,.625,.5)
OPTIONS = dict(SHADOWS_ENABLED=False,WATER_OPTICS=0)
LATE = """#version 330 compatibility
out vec2 lmcoord,texcoord;
out vec4 glcolor;
void main() {
    gl_Position = vec4(gl_Vertex.xy, 0.984375, 1.0);
    texcoord = lmcoord = vec2(0.5);
    glcolor = vec4(0.75, 0.625, 0.25, 0.5);
}
"""


def fill(color):
    return [[color]*W for _ in range(H)]


def bindings(ceiling=1,sky=0,eye=0,blind=0,dark=0,rain=0,access=0,night=False,height=64):
    return [('gbufferProjectionInverse','m4',matrix_uniform(INV)),
            ('gbufferModelViewInverse','m4',matrix_uniform(IDENTITY4)),
            ('cameraPositionInt','i3',(0,height,0)),('cameraPositionFract','f3',(0,0,0)),
            ('eyeBrightnessSmooth','i2',(0,access)),('fogColor','f3',FOG[ceiling]),
            ('sunPosition','f3',(0,-1 if night else 1,0)),('upPosition','f3',(0,1,0)),
            ('hasSkylight','i1',(sky,)),('hasCeiling','i1',(ceiling,)),('rainStrength','f1',(rain,)),
            ('isEyeInWater','i1',(eye,)),('blindness','f1',(blind,)),('darknessFactor','f1',(dark,))]


def category(active,end=0):
    # This uniform exists only on the revised tree.
    return [('auroraEndBiome','i1',(end,))] if active else []


def distance(x,y,z):
    return math.hypot(*reconstruct_view(((x+.5)/W,(y+.5)/H),z,INV))


def expected(source,ray,ceiling,vision=1.,blend='mix'):
    density = .0084 if ceiling else .0039
    trans = math.exp(-max(ray-24.,0.)*density*vision)
    if blend=='mix':
        fog = [((v+.055)/1.055)**2.4 if v>.04045 else v/12.92 for v in FOG[ceiling]]
        return tuple(a*trans+b*(1.-trans) for a,b in zip(source,fog))
    if blend=='pass':
        return source[:3]
    scale = math.sqrt(trans) if blend=='square' else trans
    return tuple(scale*v for v in source[:3])


def error(before,after,predict):
    worst = 0.
    for y,(old,new) in enumerate(zip(before,after)):
        for x,(p,q) in enumerate(zip(old,new)):
            ref = predict(p,x,y)
            require(p[3]==q[3] and all(map(math.isfinite,p+q)),'Changed alpha or non-finite output')
            worst = max(worst,max(abs(a-b) for a,b in zip(ref,q[:3])))
    require(worst<.00002,'Fog reference mismatch '+str(worst))
    return worst


def deferred(runner,trees):
    # Surface validity, far-clear depth, near field and sky are independent.
    z = [f32((1-1/d)*512/511) for d in (8,16,20,24,36,96,128,192,256,320)] + [1.]
    depth = [[(v,0,0,1) for v in z] for _ in range(H)]
    surface = [[(.5,1.,.5,float(y!=0)) for _ in z] for y in range(H)]
    tex = [('colortex0',fill(BASE),'RGBA32F'),('colortex1',surface,'RGBA32F'),
           ('colortex2',fill((1.,0.,0.,1.)),'RGBA32F'),('depthtex1',depth,'R32F'),('depthtex2',depth,'R32F')]
    cases = [
        ('ceiling',{},{}),('open',{},dict(ceiling=0)),
        ('ceiling-weather',{},dict(access=240,night=True,height=300,rain=1)),
        ('open-weather',{},dict(ceiling=0,access=240,night=True,height=-30,rain=1)),
        ('partial-vision',{},dict(blind=.25,dark=.5)),
        ('end',{},dict(ceiling=0,sky=1)),('end-water',{},dict(ceiling=0,sky=1,eye=1)),
        ('blind',{},dict(blind=1)),('dark',{},dict(dark=1)),
        ('water',{},dict(eye=1)),('lava',{},dict(eye=2)),('snow',{},dict(eye=3)),
        ('disabled',dict(FOG_ENABLED=0),{}),('clear',dict(FOG_DENSITY=0.),{}),
        ('legacy',dict(SCENE_COLOR_MODE=0),{}),('debug',dict(DEBUG_VIEW=5),{}),
        ('skylit',{},dict(ceiling=0,sky=1,access=240)),
        ('skylit-rain',{},dict(ceiling=0,sky=1,access=210,rain=.8,night=True)),
        ('cave',{},dict(ceiling=0,sky=1)),('skylit-ceiling',{},dict(sky=1,access=240))]
    results,frames = {},{}
    for name,cfg,env in cases:
        changed_expected = name in ('open','ceiling','open-weather','ceiling-weather','partial-vision','end')
        u = bindings(**env)+[('shadowLightPosition','f3',(0,1,0))]
        optional = {k for k,_,_ in u+tex}-{'colortex0','colortex1'}
        if changed_expected:
            optional -= {'depthtex1','fogColor','hasCeiling','hasSkylight','isEyeInWater'}
        pair = []
        for active,tree in enumerate(trees):
            bind(tree)
            shader = runner.pair('deferred',dict(OPTIONS,**cfg))
            pair.append(runner.render(name,shader,W,H,tex,u+category(active,int(name.startswith('end'))),
                                      optional=optional,extra_targets=TARGETS))
        old,new = pair
        changed = sum(a!=b for x,y in zip(old,new) for a,b in zip(x,y))
        require((changed>0)==(changed_expected),name+' changed unexpectedly')
        if name in ('skylit','skylit-rain'):
            require(new[3][7]!=BASE,name+' missing skylit fog control')
        else:
            require(old==fill(BASE),name+' unexpected baseline tint')
        largest = 0.
        if changed_expected:
            def predict(p,x,y):
                if not y or z[x]==1.:
                    return p[:3]
                return expected(p,distance(x,y,z[x]),env.get('ceiling',1),.5 if name=='partial-vision' else 1.)
            largest = error(old,new,predict)
            require(new[0]==old[0] and all(a[-1]==b[-1] and a[0]==b[0] for a,b in zip(old,new)),name+' near/sky')
            frames[name] = new
        results[name] = dict(changed=changed,max_error=largest)
        if name=='ceiling':
            for slot in (1,2):
                layers = []
                for active,tree in enumerate(trees):
                    bind(tree)
                    layers.append(runner.render(name,runner.pair('deferred',OPTIONS),W,H,tex,u+category(active),
                                  optional=optional,extra_targets=TARGETS,read_target=slot))
                require(layers[0]==layers[1],'Deferred water snapshot changed')
                require(layers[1][3][6]==(BASE[:3]+(1.,) if slot==1 else depth[3][6]),'Snapshot not populated')
    for key in ('ceiling','open'):
        require(frames[key]==frames[key+'-weather'],'Unskylit air depends on time, rain, Y or sky light')
    require(frames['open']==frames['end'],'End and open unskylit air differ at equal native color')
    # Use a fully sky-lit lightmap and unprotected surface for this control.
    # Old programs receive no category uniform. They should reveal the
    # solar modulation that the End branch now suppresses.
    tex[2] = ('colortex2',fill((0.,1.,0.,1.)),'RGBA32F')
    observations = {}
    for name,sky,ceiling,end in [('end',1,0,1),('overworld',1,0,0),('vault',0,1,0)]:
        pair = []
        for active,tree in enumerate(trees):
            bind(tree)
            shader = runner.pair('deferred',OPTIONS)
            frames = []
            for night in (False,True):
                u = bindings(ceiling=ceiling,sky=sky,night=night,access=240)
                u += [('shadowLightPosition','f3',(0,1,0))]+category(active,end)
                frames.append(runner.render(name,shader,W,H,tex,u,extra_targets=TARGETS))
            pair.append(frames)
        old,new = pair
        if name=='overworld':
            require(old==new and old[0]!=old[1],'Overworld day/night control')
        else:
            require(new[0]==new[1],name+' celestial tint leaks')
            # The independent fog reference starts at the unmodified source.
            for frame in new:
                def native(p,x,y):
                    if not y or z[x]==1.:
                        return p[:3]
                    return expected(p,distance(x,y,z[x]),ceiling)
                error(fill(BASE),frame,native)
            if end:
                require(old[0]!=old[1],'Missing baseline End contrast')
                for slot,reference in [(1,BASE[:3]+(1.,)),(2,depth[3][6])]:
                    snapshot = runner.render(name,shader,W,H,tex,u,extra_targets=TARGETS,read_target=slot)
                    require(snapshot[3][6]==reference,'End pre-fog snapshot changed')
        observations[name] = dict(hasSkylight=sky,hasCeiling=ceiling,auroraEndBiome=end,
                                  baseline_day=old[0][3][6],baseline_night=old[1][3][6],
                                  candidate_day=new[0][3][6],candidate_night=new[1][3][6])
    return results,observations


def weather(runner,trees):
    vertex = runner.scratch/'late.vert'
    gpu.write_text(vertex,LATE)
    tex = [(k,[[(1.,1.,1.,1.)]],'RGBA32F') for k in ('gtexture','lightmap')]
    tests = [('alpha',(770,771),'mix'),('replace',(1,0),'mix'),('add',(1,1),'add'),
             ('alpha-add',(770,1),'add'),('square',(768,1),'square'),('other',(774,771),'pass')]
    results = {}
    for prefix,ceiling,end in [('open-',0,0),('ceiling-',1,0),('end-',0,1)]:
        for name,blend,op in tests:
            u = bindings(ceiling=ceiling,sky=end)+[('viewWidth','f1',(W,)),('viewHeight','f1',(H,)),
                                         ('blendFunc','i4',blend+(1,0))]
            pair = []
            for active,tree in enumerate(trees):
                bind(tree)
                fs = runner.pair('gbuffers_weather',OPTIONS)[1]
                pair.append(runner.render(name,(vertex,fs),W,H,tex,u+category(active,end)))
            old,new = pair
            require(all(p[3]==.5 for row in old for p in row),'Weather source alpha')
            require((old==new)==(op=='pass'),'Unexpected late fog response')
            largest = error(old,new,lambda p,x,y:expected(p,distance(x,y,.9921875),ceiling,blend=op))
            results[prefix+name] = dict(max_error=largest)
    return results


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    refs = parser.add_mutually_exclusive_group(required=True)
    refs.add_argument('--reference',help='Git revision with the previous shaders')
    refs.add_argument('--previous',type=Path,help='Previous shaders directory')
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    out = args.report.resolve()
    saved = gpu.SHADERS
    require(not out.exists() and saved not in out.parents and args.shaders.resolve() not in out.parents,
            'Need fresh output outside shaders')
    if args.previous:
        require(args.previous.resolve() not in out.parents,'Output inside reference shaders')
    try:
        with TemporaryDirectory(dir=out.parent,prefix='fog-') as tmp:
            scratch = Path(tmp)
            previous = args.previous
            revision = None
            if args.reference:
                revision,folder = archived_tree(scratch,args.reference)
                previous = folder/'shaders'
            trees = (previous,args.shaders)
            digests = list(map(bind,trees))
            require(digests[0]!=digests[1],'Need different shader builds')
            with sequence(scratch,args.cxx) as runner:
                opaque,lighting = deferred(runner,trees)
                late = weather(runner,trees)
                result = dict(ok=True,scope=__doc__,gl=runner.gl,size=[W,H],reference_commit=revision,
                              previous_sha256=digests[0],shader_sha256=digests[1],snapshot_equal=True,
                              deferred=opaque,late=late,lighting=lighting)
            require(digests==list(map(bind,trees)),'Inputs changed')
    finally:
        bind(saved)
    gpu.write_text(out,json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
