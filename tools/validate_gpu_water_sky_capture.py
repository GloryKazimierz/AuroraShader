"""Native skybasic and deferred MRT readbacks for the underwater sky marker.

The GPU draws a real background. Each column of the deferred fixture then
changes one item of evidence. Authored negative controls are not game captures.
"""
import math
from pathlib import Path
import struct

import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_gpu_water_capture import DEFERRED_TARGETS
from validate_gpu_water_underwater import finite_pool_scene
from validate_settings_profiles import load_profiles


SKY = (64, 1, 0, 0)
# Columns 0 and 1 carry a real tag and an independently authored reference.
# In bypass modes the latter prevents a missing producer from masking a bad reader.
COLUMNS = ('drawn', 'single', 'untouched', 'blocker', 'double', 'celestial', 'cloud',
           'bad-g', 'bad-b', 'bad-a', 'depth1', 'depth2', 'both-depths', 'surface')
W, H = len(COLUMNS), 4
ZERO = (0., 0., 0., 0.)


def _read(runner, slot):
    raw = Path(str(runner.last_output)+'.slot'+str(slot)).read_bytes()
    require(len(raw) == W*H*16, 'Unexpected sky capture size')
    values = list(struct.iter_unpack('<4f', raw))
    return [values[y*W:(y+1)*W] for y in range(H)]


def _uniforms(eye):
    # Vertical view, looking up from the water. The model matrix here is the
    # inverse of the view-to-player rotation in the finite-pool fixture.
    scene = finite_pool_scene(W, H, pitch=-90.)
    u = {k: (t,v) for k,t,v in scene['uniforms']}
    model = ((1.,0.,0.,0.), (0.,0.,1.,0.), (0.,-1.,0.,0.), (0.,0.,0.,1.))
    u.update(gbufferModelView=('m4',matrix_uniform(model)),
             skyColor=('f3',(.27,.48,.76)), isEyeInWater=('i1',(eye,)),
             viewWidth=('f1',(W,)), viewHeight=('f1',(H,)),
             moonPosition=('f3',(0.,0.,1.)), moonPhase=('i1',(0,)),
             frameTimeCounter=('f1',(17.,)))
    return [(name,t,v) for name,(t,v) in u.items()]


def _draw_sky(runner, pair, uniforms, stage):
    # compile_glsl.configure supplies 4, 5 and 6 for SKY, STARS and VOID.
    bindings = uniforms + [('renderStage','i1',(stage,))]
    rgb = runner.render('Exit sky stage '+str(stage), pair, W, H,
                        uniforms=bindings, storage='RGBA16F', capture_all=True,
                        extra_targets=((1,1,'RGBA8'),), additive_target=1,
                        optional=[n for n,_,_ in bindings])
    tags = _read(runner,1)
    codes = {tuple(round(v*255) for v in p) for row in tags for p in row}
    require(len(codes)==1, 'Nonuniform sky tag')
    require(all(all(map(math.isfinite,p)) for row in rgb for p in row), 'Invalid sky color')
    return rgb, tags, codes.pop()


def _deferred(runner, settings, uniforms, sky, tags, active, label):
    def repeat(row):
        return [list(row) for _ in range(H)]

    # Independent byte records include the sum of two backgrounds and the
    # previous native-cloud route's sky plus a single celestial overlay.
    codes = (SKY, (0,0,0,0), (255,0,0,0), (128,2,0,0), (80,1,1,0), (128,0,0,1),
             (64,0,0,0), (64,1,1,0), (64,1,0,1), SKY, SKY, SKY, SKY)
    controls = [tuple(c/255. for c in code) for code in codes]
    owners = [[row[0]]+controls for row in tags]
    surface = repeat([(.5,.5,1.,.25 if name=='surface' else 0.) for name in COLUMNS])
    def depth(which):
        return repeat([(.75 if name in (which, 'both-depths') else 1.,0.,0.,1.)
                       for name in COLUMNS])

    textures = [('colortex0',sky,'RGBA16F'), ('colortex1',surface,'RGBA16'),
                ('colortex2',repeat([ZERO]*W),'RGBA16'), ('colortex8',owners,'RGBA8'),
                ('depthtex1',depth('depth1'),'R32F'), ('depthtex2',depth('depth2'),'R32F'),
                ('shadowtex1',[[(1.,0.,0.,1.)]],'R32F')]
    color = runner.render(label, runner.pair('deferred',settings), W, H,
                          textures, uniforms, storage='RGBA16F', capture_all=True,
                          extra_targets=DEFERRED_TARGETS,
                          optional=[n for n,_,_ in textures+uniforms])
    require(color==sky, label+' sky color changed')
    # Output slots 1..5 correspond to colortex 5,6,7,8,9 independently
    # of which local framebuffer attachment the harness binds to each slot.
    for slot in (1,3,4):
        require(all(p==ZERO for row in _read(runner,slot) for p in row),
                label+' nonempty slot '+str(slot))
    require(all(p[0]==1. for row in _read(runner,2) for p in row), label+' W1 depth')
    shares = _read(runner,5)
    for row in shares:
        for name,p in zip(COLUMNS,row):
            expected = -2. if active and name in ('drawn','single') else -1.
            require(p[0]==expected, f'{label} {name}: q={p[0]} expected {expected}')
    return dict(label=label, q=[p[0] for p in shares[0]],
                certified=sum(p[0]==-2. for row in shares for p in row))


def sky_capture_tests(runner):
    profiles = load_profiles(gpu.SHADERS.parent)
    records = []
    controls = {}
    for name,profile,override,eye in (
            ('high','WATER_HIGH',{},1), ('ultra','WATER_ULTRA',{},1),
            ('aurora','WATER_AURORA',{},1), ('above','WATER_HIGH',{},0),
            ('stock-sky','WATER_HIGH',dict(SKY_STYLE=0),1),
            ('disabled','WATER_HIGH',dict(WATER_UNDERWATER=0),1),
            ('no-rays','WATER_HIGH',dict(WATER_SCREEN_REFLECTIONS=0),1),
            ('diagnostic','WATER_HIGH',dict(WATER_DIAGNOSTIC=2),1)):
        settings = dict(profiles[profile], IRIS_FEATURE_PER_BUFFER_BLENDING=True,
                        IRIS_FEATURE_COMPUTE_SHADERS=True, IRIS_FEATURE_CUSTOM_IMAGES=True)
        settings.update(override)
        uniforms = _uniforms(eye)
        sky_pair = runner.pair('gbuffers_skybasic', settings)
        sky,tags,code = _draw_sky(runner,sky_pair,uniforms,4)
        active = name in ('high','ultra','aurora')
        if active:
            require(code==SKY, name+' missing single sky producer')
        if name=='high':
            for stage in (5,6):
                _,_,other = _draw_sky(runner,sky_pair,uniforms,stage)
                require(other==(255,0,0,0), 'Stars or void certified a clear sky')
                controls[str(stage)] = other
        row = _deferred(runner,settings,uniforms,sky,tags,active,name)
        records.append(dict(row,tag=code))
    return dict(columns=COLUMNS, cases=records, width=W, height=H, non_sky_tags=controls,
                draws=2*len(records)+len(controls), w1_empty=True, late_records_reset=True,
                native_color_exact=True, scope=__doc__)
