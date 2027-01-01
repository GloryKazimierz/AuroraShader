"""Protect the visible first-person layer from stale world light and fog.

Native OpenGL, real gbuffers_hand fragment and deferred passes. A test vertex
supplies hand attributes. The two depth copies, background and shadow map
are synthetic. Iris draw order and Minecraft appearance need live testing.
"""
import argparse
import json
import math
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
from validate_foliage import IDENTITY4
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_capture import constant, DEFERRED_TARGETS, GEOMETRY_VERTEX
from validate_iris_water_patch import archived_tree


REFERENCE = '2a261677b516ceffe97ad598e075ecbe7fe7dcd8'
ZERO = (0.,0.,0.,0.)
OPTICS = dict(WATER_OPTICS=1,WATER_STYLE=1,IRIS_FEATURE_PER_BUFFER_BLENDING=True)
# One step above .5 and one below it in the same depth range.
EPS = 2**-24
DEPTHS = ((.25,.75),(.5,1.),(.5,.5+EPS),(0.,.125),
          (.5,.5),(.5,.5-EPS),(.75,.25),(.997,.997),
          (.5,-.1),(.5,1.1),(.25,math.inf),(.25,math.nan))
W,H = len(DEPTHS),4


def hand(runner,vertex,options,active):
    pair = (vertex,runner.pair('gbuffers_hand',options)[1])
    # Four different coverages, all above the cutout threshold.
    alphas = (.25,.5,.75,1.)
    source = [[(.75,.5,.25,a)]*W for a in alphas]
    uniforms = [('testLightmap','f2',(.5,.5)),('testNormal','f3',(0,1,0)),
                ('testColor','f4',(1.,1.,1.,1.)),('alphaTestRef','f1',(.1,))]
    textures = [('gtexture',source,'RGBA32F'),('lightmap',[[(.75,1.,.875,1.)]],'RGBA32F')]
    color = runner.render('Hand RGB',pair,W,H,textures,uniforms,storage='RGBA16F',
                          extra_targets=((1,1,'RGBA8'),) if active else (),optional={'testNormal'})
    require(all(p[3]==alphas[y] and p[0]>p[2]>0 for y,row in enumerate(color) for p in row),
            'Unexpected hand source or row order')
    return color


def deferred(runner,options,active,scene,shadow,variant):
    near = [[(a,0.,0.,1.) for a,b in DEPTHS]]*H
    pre = [[(b,0.,0.,1.) for a,b in DEPTHS]]*H
    if variant=='pre-size':
        pre = [[(1.,0.,0.,1.)]]
    elif variant=='no-proof':
        pre = constant((-1.,0.,0.,1.),W,H)
    elif variant=='current-size':
        near = [[(.125,0.,0.,1.)]]
    elif variant=='bad-depth':
        near = [[(d,0.,0.,1.) for d in (-.1,1.1,math.inf,math.nan)]*3]*H
    # Up/down facing sky-lit backgrounds, a block-lit cave, then an invalid sky.
    surfaces = [[n]*W for n in ((.5,1.,.5,1.),(.5,0.,.5,1.),(.5,1.,.5,1.),(.5,.5,.5,0.))]
    lights = [[(1.,0.,0.,1.) if y==2 else (0.,1.,0.,1.)]*W for y in range(H)]
    textures = [('colortex0',scene,'RGBA16F'),('colortex1',surfaces,'RGBA16'),
                ('colortex2',lights,'RGBA16'),('depthtex1',near,'R32F'),('depthtex2',pre,'R32F'),
                ('shadowtex1',constant((shadow,0,0,1),32,32),'R32F')]
    if active:
        textures.append(('colortex8',constant(ZERO,W,H),'RGBA8'))
    matrices = ['gbufferProjectionInverse','gbufferModelViewInverse','shadowProjection','shadowModelView']
    # Keep foreground controls clear of the separate shadow-frustum fade.
    projection = ((.5,0.,0.,0.),(0.,.5,0.,0.),(0.,0.,.5,0.),(0.,0.,0.,1.))
    u = [(k,'m4',matrix_uniform(projection if k=='shadowProjection' else IDENTITY4)) for k in matrices]
    u += [('shadowLightPosition','f3',(0.,1.,0.)),('sunPosition','f3',(0.,1.,0.)),
          ('upPosition','f3',(0.,1.,0.)),('rainStrength','f1',(0.,)),('hasSkylight','i1',(1,)),
          ('hasCeiling','i1',(0,)),('isEyeInWater','i1',(0,)),('blindness','f1',(0.,)),
          ('darknessFactor','f1',(0.,)),('cameraPositionInt','i3',(0,64,0)),
          ('cameraPositionFract','f3',(0.,0.,0.)),('eyeBrightnessSmooth','i2',(0,240)),
          ('fogColor','f3',(.2,.3,.4))]
    targets = DEFERRED_TARGETS if active else DEFERRED_TARGETS[:2]
    frame = runner.render('Foreground resolve',runner.pair('deferred',options),W,H,textures,u,
                          storage='RGBA16F',extra_targets=targets,capture_all=True,
                          optional={n for n,_,_ in textures+u}-{'colortex0','colortex1'})
    slots = [sum(frame,[])]
    for slot,_,_ in targets:
        data = Path(str(runner.last_output)+'.slot'+str(slot)).read_bytes()
        require(len(data)==16*W*H,'Missing MRT')
        slots.append(list(struct.iter_unpack('<4f',data)))
    return slots


def compare(runner,trees):
    vertex = runner.scratch/'hand.vert'
    gpu.write_text(vertex,GEOMETRY_VERTEX)
    hashes = {k:bind(tree) for k,tree in trees.items()}
    cases = {}
    for label,override,shadow in (
            ('default',{},1.),('pcf-blocked',{},.01),('legacy',dict(SCENE_COLOR_MODE=0),1.),
            ('debug',dict(DEBUG_VIEW=5),1.),('no-shadows',dict(SHADOWS_ENABLED=False),1.),
            ('fog-only',dict(LIGHTING_STRENGTH=0.,SHADOWS_ENABLED=False),1.),
            ('neutral',dict(LIGHTING_STRENGTH=0.,FOG_ENABLED=0,SHADOWS_ENABLED=False),1.),
            ('fallback',dict(WATER_OPTICS=1,IRIS_FEATURE_PER_BUFFER_BLENDING=False),1.),
            ('optics',OPTICS,1.)):
        active = label=='optics'
        opts = {} if label=='default' else dict(FOG_START=0.,FOG_DENSITY=.02)
        opts.update(override)
        frames = {}
        for tag,tree in trees.items():
            bind(tree)
            color = hand(runner,vertex,opts,active)
            if tag=='baseline':
                original = color
            require(color==original,label+' hand program changed')
            frames[tag] = deferred(runner,opts,active,color,shadow,'matched')
        before,after = frames['baseline'],frames['candidate']
        require(before[1:]==after[1:],label+' auxiliary attachments changed')
        scene = sum(original,[])
        changed = peak = 0
        for i,(old,new) in enumerate(zip(before[0],after[0])):
            a,b = DEPTHS[i%W]
            front = 0<=a<b<=1
            require(new==(scene[i] if front else old) and new[3]==scene[i][3],label+' RGB/alpha '+str(i))
            if front:
                require(after[1][i]==ZERO and after[2][i]==(1.,0.,0.,1.),'Foreground entered snapshot')
                if active:
                    require(after[3][i]==after[4][i]==ZERO and after[5][i]==(-1.,0.,0.,1.),
                            'Invalid auxiliary reset')
            changed += old!=new
            peak = max(peak,max(abs(x-y) for x,y in zip(old,new)))
        require((changed>0)==(label!='neutral'),label+' ineffective control')
        require(after[0][4]!=scene[4] or label in ('neutral','fog-only'),'Equal depth lost lighting')
        if active:
            require(after[1][4][3]==1. and after[5][4][0]>0.,'No positive snapshot control')
            expected = deferred(runner,opts,True,original,shadow,'no-proof')
            mismatch = deferred(runner,opts,True,original,shadow,'pre-size')
            require(expected==mismatch and mismatch[0][0]!=scene[0],'Wrong pre-hand size fallback')
            for variant in ('bad-depth','current-size'):
                damaged = deferred(runner,opts,True,original,shadow,variant)
                for index,(values,reference) in enumerate(zip(damaged,[scene,*expected[1:]])):
                    for pos,(pixel,goal) in enumerate(zip(values,reference)):
                        require(pixel==goal,f'{variant} slot {index} at {pos} got {pixel}, expected {goal}')
        cases[label] = dict(changed=changed,peak_rgb_difference=peak,
                            source=scene[0],previous=before[0][0],candidate=after[0][0])
    require(all(bind(tree)==hashes[tag] for tag,tree in trees.items()),'Shader source changed')
    return dict(shader_sha256=hashes,cases=cases,size=[W,H],foreground_per_case=16,
                mismatched_depth_sizes=True,invalid_depth_controls=True,gl=runner.gl)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    path = args.report.resolve()
    current = gpu.SHADERS
    candidate = args.shaders.resolve(strict=True)
    require(not path.exists() and candidate not in path.parents and current not in path.parents,
            'Choose a new report outside shaders')
    try:
        with TemporaryDirectory(dir=path.parent,prefix='hand-') as tmp:
            work = Path(tmp)
            commit,baseline = archived_tree(work,REFERENCE)
            with sequence(work,args.cxx) as runner:
                result = compare(runner,dict(baseline=baseline/'shaders',candidate=candidate))
            result.update(scope=__doc__,reference_commit=commit,ok=True)
    finally:
        bind(current)
    with path.open('x',encoding='utf8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print('PASS',[(name,item['changed']) for name,item in result['cases'].items()])


if __name__=='__main__':
    main()
