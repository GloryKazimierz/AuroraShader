"""Read back the production deferred receiver and final shadow debug views.

Synthetic projection sweeps across both sides of the light frustum. Clear,
opaque and striped maps exercise the actual comparison filters. No in-game
camera, weather transitions or scene performance measurement.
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
from validate_foliage import IDENTITY4
from validate_iris_water_patch import archived_tree


# Binary fractions produce exact endpoints and 64 steps across the XY band.
STEP = 1024
PAD = 64
W,H = STEP+1+PAD*2,4
POSITIONS = [(i-PAD)/STEP for i in range(W)]
SCENE = (.5,.375,.25,.625)
NORMALS = ((.5,1.,.5,1.),(.5,0.,.5,1.),(.5,1.,.5,1.),(.5,.5,.5,0.))
LEVELS = ((0.,1.),(0.,1.),(1.,0.),(0.,0.))
MAP = 256


def data(pattern):
    # Each column supplies a different NDC z. The projection redirects
    # that component to the desired light axis. Unused axes stay at .5.
    depth = [[(.25+.5*t,0.,0.,1.) for t in POSITIONS]]*H
    shadow = [[(float(pattern=='clear' or (pattern=='stripes' and x%2)),0.,0.,1.)
               for x in range(MAP)]]*MAP
    return [('colortex0',[[SCENE]*W]*H,'RGBA32F'),
            ('colortex1',[[n]*W for n in NORMALS],'RGBA32F'),
            ('colortex2',[[(a,b,0.,1.)]*W for a,b in LEVELS],'RGBA32F'),
            ('shadowtex1',shadow,'R32F'),('depthtex1',depth,'R32F'),('depthtex2',depth,'R32F')]


def draw(runner,tree,axes,mode,debug,textures,**options):
    bind(tree)
    projection = [(0.,0.,2. if key in axes else 0.,0.) for key in 'xyz']+[(0.,0.,0.,1.)]
    u = [('shadowProjection','m4',matrix_uniform(projection)),('shadowLightPosition','f3',(0.,1.,0.)),
         ('hasSkylight','i1',(1,)),('hasCeiling','i1',(0,)),('auroraEndBiome','i1',(0,)),
         ('rainStrength','f1',(0.,))]
    u += [(k,'m4',matrix_uniform(IDENTITY4)) for k in
          ('gbufferProjectionInverse','gbufferModelViewInverse','shadowModelView')]
    settings = dict(SHADOW_FILTER=mode,SHADOW_BIAS_MODE=1,SHADOW_SOFTNESS=1.0,
                    WATER_OPTICS=0,LIGHT_PALETTE=0,FOG_ENABLED=0,DEBUG_VIEW=debug)
    settings.update(options)
    pair = runner.pair('final' if debug else 'deferred',settings)
    required = set()
    if debug==0:
        required.update(('colortex0','colortex1','colortex2'))
    if debug in (0,5) and settings.get('SHADOWS_ENABLED',True):
        required.update(('colortex1','depthtex1','shadowtex1','shadowProjection'))
    optional = {k for k,_,_ in textures+u}-required
    return runner.render('Boundary '+axes,pair,W,H,textures,u,optional=optional,
                         extra_targets=() if debug else TARGETS)


def coverage(t,axes):
    dist = min(t,1.-t)
    x = max(0.,min(1.,dist*(64. if 'z' in axes else 16.)))
    return x*x*(3.-2.*x)


def compare(runner,trees,axes,mode,textures,pattern,**options):
    rows = []
    for tree in trees:
        rows.append([draw(runner,tree,axes,mode,debug,textures,**options) for debug in (5,0)])
    (old,lit),(new,scene) = rows
    bypass = options.get('SCENE_COLOR_MODE')==0 or not options.get('SHADOWS_ENABLED',True)
    changed = interior = outside = 0
    worst = light_error = 0.
    for y in range(H):
        for i,t in enumerate(POSITIONS):
            base = old[y][i][0]
            strength = 1. if bypass else coverage(t,axes)
            target = 1.-strength*(1.-base) if y<3 else 0.
            pixel = new[y][i]
            v = pixel[0]
            require(0.<=v<=1. and pixel==(v,v,v,1.),'Invalid visibility or alpha')
            worst = max(worst,abs(v-target))
            same = new[y][i]==old[y][i] and scene[y][i]==lit[y][i]
            if strength==1.:
                require(same,'Center or bypass changed')
                interior+=1
            if not 0.<=t<1.:
                require(same and v==float(y<3),'Out-of-map fallback changed')
                outside+=1
            if not same:
                changed+=1
            # Decode the applied direct contribution independently from the
            # production lit pixel. Ambient, cave and invalid layers stay put.
            scale = (.65+.55*v if y==0 else .65 if y==1 else 1.)
            require(scene[y][i][3]==SCENE[3],'Deferred changed alpha')
            light_error = max(light_error,max(abs(scene[y][i][c]-SCENE[c]*scale) for c in range(3)))
    require(worst<1e-6 and light_error<2e-6,'Debug visibility disagrees with lighting')
    if bypass or pattern=='clear':
        require(changed==0,'Unexpected clear or bypass changes')
    else:
        require(changed>0,'No fade applied')
    def edge(view):
        return max(abs(b[0]-a[0]) for a,b in zip(view[0],view[0][1:]))
    if pattern=='dark' and not bypass:
        samples = [p[0] for p in new[0]]
        require(all(a>=b for a,b in zip(samples[:W//2],samples[1:W//2+1])) and
                all(a<=b for a,b in zip(samples[W//2:],samples[W//2+1:])),
                'Continuous map faded in the wrong direction')
        require(samples[PAD]==samples[-1-PAD]==1. and samples[W//2]==0.,'Coverage endpoints')
        half = 8 if 'z' in axes else 32
        require(samples[PAD+half]==samples[-1-PAD-half]==.5,'Half-band weight')
        require(edge(new)<.10 and edge(new)<edge(old),'Abrupt transition')
    return dict(axes=axes,filter=mode,map=pattern,options=options,changed=changed,
                identical_interior_or_bypass=interior,identical_outside=outside,
                max_visibility_error=worst,max_rgb_error=light_error,
                previous_step=edge(old),candidate_step=edge(new))


def suite(runner,trees):
    cases = []
    dark = data('dark')
    for mode in range(4):
        for axes in ('x','y','z','xy'):
            cases.append(compare(runner,trees,axes,mode,dark,'dark'))
    stripes = data('stripes')
    for mode in range(4):
        cases.append(compare(runner,trees,'x',mode,stripes,'stripes',SHADOW_BIAS_MODE=0))
        cases.append(compare(runner,trees,'x',mode,dark,'dark',SCENE_COLOR_MODE=0))
    cases.append(compare(runner,trees,'x',1,data('clear'),'clear'))
    cases.append(compare(runner,trees,'x',1,dark,'dark',SHADOWS_ENABLED=False))
    for debug in (4,6):
        a,b = [draw(runner,tree,'x',2,debug,stripes) for tree in trees]
        require(a==b and min(p[0] for row in a for p in row)==0.
                and max(p[0] for row in a for p in row)==1.,'Raw depth or bias debug')
    return cases


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    refs = parser.add_mutually_exclusive_group(required=True)
    refs.add_argument('--reference',help='Git revision containing the earlier shaders')
    refs.add_argument('--previous',type=Path,help='Earlier shaders directory')
    args = parser.parse_args()
    out = args.report.resolve()
    current = gpu.SHADERS
    require(not out.exists() and current not in out.parents and args.shaders.resolve() not in out.parents,
            'Choose a new report outside shaders')
    if args.previous:
        require(args.previous.resolve() not in out.parents,'Report inside previous shaders')
    try:
        with TemporaryDirectory(dir=out.parent,prefix='shadow-') as tmp:
            work = Path(tmp)
            previous,revision = args.previous,None
            if args.reference:
                revision,folder = archived_tree(work,args.reference)
                previous = folder/'shaders'
            trees = (previous,args.shaders)
            before,after = map(bind,trees)
            require(before!=after,'Expected distinct shader trees')
            with sequence(work,args.cxx) as runner:
                cases = suite(runner,trees)
                result = dict(ok=True,scope=__doc__,previous_sha256=before,shader_sha256=after,
                              reference_commit=revision,gl=runner.gl,filter_cases=cases,
                              size=[W,H],shadow_size=MAP,step=1./STEP,raw_and_bias_exact=True)
            require([before,after]==list(map(bind,trees)),'Shader inputs changed during run')
    finally:
        bind(current)
    gpu.write_text(out,json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
