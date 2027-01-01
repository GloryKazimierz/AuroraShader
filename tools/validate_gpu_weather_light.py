"""Paired native deferred shading with an interior lit/PCF/shadow split.

The same synthetic opaque plane and lightmap are used at each rain level.
Checks contrast, RGB palette, surface protection, raw visibility and the
optical directional fraction. No weather particles or live Minecraft input.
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
from validate_gpu_dimension_fog import BASE, H, W, IDENTITY4, TARGETS, bindings, fill, matrix_uniform
from validate_gpu_water_capture import DEFERRED_TARGETS, ENABLED
from validate_iris_water_patch import archived_tree


RAIN = (0.,.25,.5,.75,1.)
COLUMNS = (2,W//2,W-3)
# Top-facing exposed, torch-protected, cave, half torch, back, sky and hand.
LEVELS = ((0.,1.),(1.,1.),(0.,0.),(.5,1.),(0.,1.),(0.,1.),(0.,1.))


def inputs():
    require((W,H)==(11,7),'Weather fixture layout')
    def rows(fn):
        return [[fn(y)]*W for y in range(H)]
    # The left half of a 128 x 128 shadow map is clear and the right half
    # is blocked. Exactly one 3x3 PCF column is clear at the central pixel.
    # All receivers are within four blocks and well inside the shadow map.
    shadow = [[(float(x<64),0.,0.,1.) for x in range(128)]]*128
    return [('colortex0',fill(BASE),'RGBA32F'),
            ('colortex1',rows(lambda y:(.5,float(y!=4),.5,float(y!=5))),'RGBA32F'),
            ('colortex2',rows(lambda y:LEVELS[y]+(0.,1.)),'RGBA32F'),
            ('depthtex1',fill((.5,0.,0.,1.)),'R32F'),
            ('depthtex2',rows(lambda y:(.75 if y==6 else .5,0.,0.,1.)),'R32F'),
            ('shadowtex1',shadow,'R32F')]


def draw(runner,tree,tex,rain,opts,env,slot=0,debug=False):
    bind(tree)
    end = env.get('end',0)
    u = bindings(**dict(dict(ceiling=0,sky=1,access=240,rain=rain),
                        **{k:v for k,v in env.items() if k!='end'}))
    u += [('auroraEndBiome','i1',(end,)),('shadowLightPosition','f3',(0,1,0)),
          ('shadowProjection','m4',matrix_uniform(((.22,0,0,0),(0,.22,0,0),(0,0,.1,0),(0,0,0,1)))),
          ('shadowModelView','m4',matrix_uniform(IDENTITY4))]
    targets = () if debug else TARGETS
    if opts.get('WATER_OPTICS'):
        tex = tex+[('colortex8',fill((0.,0.,0.,0.)),'RGBA8')]
        targets = DEFERRED_TARGETS
    pair = runner.pair('final' if debug else 'deferred',opts)
    required = {'colortex1','depthtex1','shadowtex1'}
    if not debug:
        required.add('colortex0')
        if opts.get('LIGHTING_STRENGTH',1)>0 and opts.get('DIRECT_LIGHT',.55)>0:
            required.update(('colortex2','auroraEndBiome','hasSkylight'))
        else:
            required = {'colortex0'}
        if not opts.get('SHADOWS_ENABLED',True):
            required.discard('shadowtex1')
    optional = {k for k,_,_ in tex+u}-required
    img = runner.render('weather',pair,W,H,tex,u,optional=optional,extra_targets=targets,read_target=slot)
    require(all(math.isfinite(v) for row in img for p in row for v in p),'Non-finite output')
    return img


def visibility(x):
    return 1. if x<W//2 else 1./3 if x==W//2 else 0.


def reference(x,y,rain,active,night=False,palette=True,environment=1.,shadows=True):
    if y>=5:
        return BASE,-1.
    w = LEVELS[y][1]*(1.-LEVELS[y][0])
    smooth = rain*rain*(3.-2.*rain)
    attenuation = 1.-.8*environment*smooth if active else 1.
    vis = visibility(x) if shadows else 1.
    direct = (.55*vis*attenuation) if y!=4 else 0.
    lit = 1.-w+w*(.65+direct)
    ambient = (.56,.68,1.) if night else (.78,.88,1.)
    sunlight = (.58,.78,1.) if night else (1.,.94,.82)
    rgb = []
    t = .75*rain
    for i in range(3):
        a = (1.-t)*ambient[i]+t*(.86,.9,.96)[i]
        d = (1.-t)*sunlight[i]+t*(.94,.95,.98)[i]
        tint = (.65*a+direct*d)/(.65+direct)
        weight = .6*w*environment if palette else 0.
        rgb.append(BASE[i]*lit*(1.+weight*(tint-1.)))
    return tuple(rgb)+(BASE[3],),w*direct/lit


def measure(runner,trees):
    tex = inputs()
    rows = {}
    for name,rain,opts,env in [
        *((f'rain-{r}',r,{}, {}) for r in RAIN),
        ('moon',1.,{},dict(night=True)),('partial',1.,{},dict(blind=.25,dark=.5)),
        ('neutral',1.,dict(LIGHT_PALETTE=0),{}),
        ('no-map',1.,dict(SHADOWS_ENABLED=False),{})]:
        images = [draw(runner,t,tex,rain,opts,env) for t in trees]
        worst = 0.
        for active,img in enumerate(images):
            for y,row in enumerate(img):
                for x,p in enumerate(row):
                    ref,_ = reference(x,y,rain,active,env.get('night',False),name!='neutral',
                                      .5 if name=='partial' else 1.,name!='no-map')
                    require(p[3]==ref[3],'Alpha changed')
                    worst = max(worst,max(abs(a-b) for a,b in zip(p,ref)))
        require(worst<.000005,name+' reference error '+str(worst))
        old,new = images
        require((old==new)==(rain==0.),name+' inactive rain')
        for y in (1,2,4,5,6):
            require(new[y]==old[y],name+' protected row '+str(y))
        if name!='no-map':
            require(new[0][-1]==old[0][-1],name+' ambient changed')
        rows[name] = dict(rain=rain,max_error=worst,baseline=[old[0][x] for x in COLUMNS],
                          candidate=[new[0][x] for x in COLUMNS])
    controls = []
    for name,opts,env in [('end',{},dict(end=1)),('vault',{},dict(sky=0,ceiling=1)),
                          ('covered',{},dict(ceiling=1)),('blind',{},dict(blind=1.)),
                          ('dark',{},dict(dark=1.)),('water',{},dict(eye=1)),
                          ('legacy',dict(SCENE_COLOR_MODE=0),{}),('debug',dict(DEBUG_VIEW=5),{}),
                          ('strength-off',dict(LIGHTING_STRENGTH=0.),{}),
                          ('direct-off',dict(DIRECT_LIGHT=0.),{})]:
        old,new = (draw(runner,t,tex,1.,opts,env) for t in trees)
        require(old==new,name+' control changed')
        controls.append(name)
    # Read the actual visibility view. Rain may not enter the shadow filter.
    debug = [draw(runner,t,tex,r,dict(DEBUG_VIEW=5),{},debug=True) for t in trees for r in (0.,1.)]
    require(all(img==debug[0] for img in debug),'Visibility debug drift')
    require(all(abs(p[0]-visibility(x))<1.e-6 for x,p in enumerate(debug[0][0])),'Wrong PCF split')
    metadata = {}
    for rain in (0.,.5,1.):
        worst = 0.
        for active,tree in enumerate(trees):
            fractions = draw(runner,tree,tex,rain,ENABLED,{},slot=5)
            for y,row in enumerate(fractions):
                for x,p in enumerate(row):
                    _,q = reference(x,y,rain,active)
                    worst = max(worst,abs(p[0]-q))
                    if q<=0.:
                        require(p[0]==q,'Invalid or protected directional fraction')
        require(worst<.00025,'Invalid R16F directional fraction')
        metadata[str(rain)] = dict(max_error=worst,candidate=[fractions[0][x][0] for x in COLUMNS])
    return dict(cases=rows,unchanged=controls,directional=metadata,debug=[debug[0][0][x][0] for x in COLUMNS])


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
                results = measure(runner,trees)
                result = dict(ok=True,scope=__doc__,gl=runner.gl,size=[W,H],reference_commit=revision,
                              previous_sha256=digests[0],shader_sha256=digests[1],**results)
            require(digests==list(map(bind,trees)),'Inputs changed')
    finally:
        bind(saved)
    gpu.write_text(out,json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
