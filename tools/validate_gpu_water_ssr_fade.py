"""Check the lower angular cutoff of water SSR with real composite1 and final.

Sweep reflected direction q = dot(R, up) across -0.10 using a bright
receiver below 2 m of water. Separate columns hold banks, opaque blockers
and open sky. Inputs are synthetic. No game or shadow map is used.
Pass --baseline with a pre-fade tree to check for unrelated changes.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_transport import slab_scene, render_resolve

PITCH, H, Y = 28.,129,109
EYE = math.radians(PITCH) - math.atan((2*(Y+.5)/H-1)*math.tan(math.radians(25)))
Q = sorted([i/4000. for i in range(-404,-319)] + [-.10002,-.09998])
CONTROLS = dict(lower_bank=-.075,shore=-.015,level=.0,upper_bank=.09,flat=math.sin(EYE),
                blocked=.12,known_invalid=.12,open=.12,cave=.12,local_dark=.12)
PAD, SPAN = 20, 32
W = 2*PAD + len(Q) + SPAN*len(CONTROLS)
OPTIONS = dict(WATER_SCREEN_REFLECTIONS=1,WATER_REFLECTION_STRENGTH=.35,
               WATER_TRACE_TILES=0,WATER_REFLECTION_STEPS=64,SKY_STYLE=1,SKY_BLEND=1.,
               WATER_LAKE_GUARD=0,WATER_FFT=0,WATER_REFRACTION=0,WATER_FOAM=0,
               WATER_AURORA_REFLECTION=0,WATER_CELESTIAL_GLINT=0,CELESTIAL_GLOW=0,
               WATER_IMPACT_RIPPLES=0,FOG_ENABLED=0,SHADOWS_ENABLED=False,
               WATER_REFLECTED_CLOUDS=0,WATER_OPTICS=1)
EVIDENCE = (.125,.25,.5,1.)
BRIGHT = (4.,.875,.25,1.)


def control_x(index):
    return 2*PAD+len(Q)+SPAN*index+SPAN//2


def fixture():
    scene = slab_scene(W,H,depth=2.,pitch=PITCH)
    inputs = scene['textures']
    # Keep the 50-degree vertical projection and all plane depths unchanged.
    # Restrict horizontal field to make the angle arithmetic effectively 2D.
    scale = dict(gbufferProjection=2048.,gbufferProjectionInverse=1/2048.)
    for i,(name,kind,v) in enumerate(scene['uniforms']):
        if name == 'gbufferProjection':
            wall = .5+.5*(-v[10]+v[14]/25.)
        if name in scale:
            scene['uniforms'][i] = (name,kind,(v[0]*scale[name],)+tuple(v[1:]))
    scene['uniforms'].append(('frameTimeCounter','f1',(17.,)))
    for x in range(W):
        lane = (x-2*PAD-len(Q))//SPAN
        label = list(CONTROLS)[lane] if lane>=0 else 'bed'
        q = CONTROLS[label] if lane>=0 else Q[min(len(Q)-1,max(0,x-PAD))]
        # reflect(-V,N).up = sin(2*(normalAngle-pitch)+eyeElevation).
        n = math.radians(PITCH)+.5*(math.asin(q)-EYE)
        require(abs(n-math.radians(PITCH)) < math.acos(.95), 'Excessive slope')
        # Remove slab_scene's native checkerboard so the sweep measures only direction.
        native = inputs['colortex0'][Y][x]
        inputs['colortex0'][Y][x] = (.15,.12,.09,native[3])
        z = inputs['colortex7'][Y][x][3]
        inputs['colortex7'][Y][x] = (0.,math.cos(n),math.sin(n),z)
        if label in ('cave','local_dark'):
            inputs['colortex8'][Y][x] = (1./255.,0.,0.,0.)
        for y in range(Y-1,H):
            inputs['colortex5'][y][x] = EVIDENCE if y<Y+2 else BRIGHT
            if y<Y+2 or label=='bed':
                continue
            empty = label in ('open','cave','blocked')
            if empty:
                inputs['colortex5'][y][x] = (0.,)*4
            if label=='known_invalid':
                inputs['colortex9'][y][x] = (-1.,0.,0.,1.)
            inputs['colortex6'][y][x] = (1. if empty else wall,0.,0.,1.)
            inputs['depthtex1'][y][x] = (1. if label in ('open','cave') else wall,0.,0.,1.)
    return scene


def diff(a,b):
    return max(abs(x-y) for x,y in zip(a[:3],b[:3]))


def signature(series):
    return hashlib.sha256(b''.join(struct.pack('<4f',*p) for p in series)).hexdigest()


def metrics(row):
    step = [diff(p,q) for p,q in zip(row,row[1:])]
    left,right = Q.index(-.10002),Q.index(-.09998)
    # Maximum-channel RGB steps and Rec. 709 weighted values are measured in
    # each output's own space. The latter in final is luma, not linear light.
    luma = [sum(c*w for c,w in zip(p,(.2126,.7152,.0722))) for p in row]
    return dict(edge=diff(row[left],row[right]),luma_edge=abs(luma[right]-luma[left]),
                max_step=max(step),span=diff(row[0],row[-1]),
                rss_step=math.sqrt(sum(s*s for s in step)),
                rms_step=math.sqrt(sum(s*s for s in step)/len(step)),
                rgb=[p[:3] for p in row])


def run(runner,tree,scene):
    digest = bind(tree)
    rows = {}
    for key,opts in (('normal',{}),('off',dict(WATER_SCREEN_REFLECTIONS=0)),
                     ('zero',dict(WATER_REFLECTION_STRENGTH=0.)),('debug',dict(WATER_DIAGNOSTIC=2))):
        image = render_resolve(runner,scene,dict(OPTIONS,**opts),label=key)
        rows[key] = image[Y]
        require(all(math.isfinite(c) for pixel in image[Y] for c in pixel), 'Nonfinite '+key)
        require(all(p[3]==q[3] for p,q in zip(image[Y],scene['textures']['colortex0'][Y])), 'Alpha changed')
    # Normal final is pointwise at pixel centres. Feed the actual resolve rows
    # into the two rows of one draw, including the disabled control.
    display = runner.render('SSR display',runner.pair('final'),W,2,
                            [('colortex0',[rows['normal'],rows['off']],'RGBA32F')])
    require(all(math.isfinite(c) for row in display for pixel in row for c in pixel),'Nonfinite final')
    require(all(p[3]==q[3] for y,k in enumerate(('normal','off'))
                for p,q in zip(display[y],rows[k])), 'Display alpha changed')

    def bed(row):
        return row[PAD:PAD+len(Q)]
    def controls(row):
        return {k:row[control_x(i)] for i,k in enumerate(CONTROLS)}
    observation = controls(rows['debug'])
    actual = controls(rows['normal'])
    disabled = controls(rows['off'])
    zero = controls(rows['zero'])
    debug = bed(rows['debug'])
    r = dict(shader_sha256=digest,linear=metrics(bed(rows['normal'])),display=metrics(bed(display[0])),
             transmitted=[p[:3] for p in bed(rows['zero'])],
             off_sha256=signature(rows['off']),off_display_sha256=signature(display[1]),
             no_reflection_sha256=signature(rows['zero']),
             diagnostic_sha256=signature(rows['debug']),controls=actual,
             controls_display=controls(display[0]), classifications=observation)
    print(digest[:9], {k: {name: round(v,8) for name,v in r[k].items() if name!='rgb'}
                       for k in ('linear','display')}, flush=True)
    require(all(d[:3]==(1.,1.,1.) for q,d in zip(Q,debug) if q>-.1),'Lost full-confidence hits')
    require(all(diff(a,b)==0. for a,b,q in zip(bed(rows['normal']),bed(rows['zero']),Q) if q<=-.10002),
            'Reflection survived beyond angular cutoff')
    require(all(diff(actual[k],zero[k])>.01 and observation[k][:3]==(1.,1.,1.)
                for k in ('lower_bank','shore','level','upper_bank','flat','local_dark')), 'Bank missing')
    require(all(diff(actual[k],zero[k])==0 for k in ('blocked','known_invalid','cave')),
            'Blocked or dark source revealed sky')
    require(diff(disabled['blocked'],zero['blocked'])>.001 and diff(actual['open'],zero['open'])>.001,
            'Missing sky positive control')
    expected = dict(blocked=(1.,.2,0.),known_invalid=(1.,0.,1.),
                    open=(0.,.6,.6),cave=(0.,.6,.6))
    require(all(diff(observation[k],rgb)<1e-6 for k,rgb in expected.items()),
            'Wrong source classification')
    require(gpu.shader_digest()==digest, 'Input changed')
    return r


def compare(old,new):
    for space in ('linear','display'):
        final = new[space]
        require(final['edge']<.0001 and final['max_step']<.01 and final['span']>.1,
                'Discontinuity or missing receiver in '+space)
    if old is None:
        return None
    for k in ('off_sha256','off_display_sha256','no_reflection_sha256','diagnostic_sha256',
              'controls','controls_display'):
        require(old[k]==new[k], 'Unrelated path changed: '+k)
    for space in ('linear','display'):
        original,final = old[space],new[space]
        require(original['edge']>.2, 'Expected the old discontinuity in '+space)
        require(abs(original['span']-final['span'])<.0001 and
                final['rms_step']<.35*original['rms_step'], 'Lost range or excessive steps in '+space)
    # The fully confident scene hit replaces the sky with transmission before reflection.
    # Check every independently selected direction against that linear reference.
    errors = []
    for q,a,b,t in zip(Q,old['linear']['rgb'],new['linear']['rgb'],old['transmitted']):
        x = max(0.,min(1.,(q+.10)/.02))
        fade = (x*x*(3.-2.*x))**2
        expected = [u+fade*(v-u) for u,v in zip(t,a)]
        errors.append(diff(expected,b))
    print('max RGB residual',max(errors),flush=True)
    require(max(errors)<.0001, 'Angular profile diverged from reference')
    return max(errors)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    output = args.report.resolve()
    require(args.cxx and not output.exists() and all(t.resolve() not in output.parents
            for t in (args.shaders,args.baseline) if t),'Need a new report outside shader trees')
    scene = fixture()
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='ssr-fade-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            old = run(runner,args.baseline,scene) if args.baseline else None
            new = run(runner,args.shaders,scene)
    residual = compare(old,new)
    report = dict(ok=True,scope=__doc__,shader_sha256=new['shader_sha256'],graphics=runner.gl,
                  max_rgb_residual=residual,edge_pair=[-.10002,-.09998],options=OPTIONS,
                  reflected_y=Q,controls=CONTROLS,before=old,after=new)
    gpu.write_text(output,json.dumps(report,allow_nan=False,indent=2)+'\n')


if __name__ == '__main__':
    main()
