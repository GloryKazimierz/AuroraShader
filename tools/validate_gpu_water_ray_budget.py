"""Test angle stability and corner occlusion in the production water ray query.

A known wall fills the viewport, so moving the projected endpoint inside the
same pixel cannot expose the sky. No game frame or off-screen scene is used.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import struct
import tempfile

import compile_glsl as glsl
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_depth import matrix_uniform
from validate_water_screen_reflection import perspective, inverse, project

SIZE = 192
PROJECTION = perspective(90.,1.)
INVERSE = inverse(PROJECTION)
OPTIONS = dict(WATER_OPTICS=1, WATER_SCREEN_REFLECTIONS=1, IRIS_FEATURE_PER_BUFFER_BLENDING=True)
WALL = (4.,2.,1.,1.)
SIDE = (.125,.5,2.,1.)
OFFSETS = (0., .001, -.001, .01, -.01, .1, -.1, .25, -.25)

PROBE = """
uniform sampler2D rayFrom, rayTo;
layout(location=0) out vec4 status;
layout(location=1) out vec4 data;
void main() {
    ivec2 q = ivec2(gl_FragCoord.xy), pixel;
    vec3 point, rgb;
    int steps, outcome;
    float distance, confidence;
    vec3 origin = texelFetch(rayFrom,q,0).xyz;
    vec3 direction = texelFetch(rayTo,q,0).xyz - origin;
    bool hit = traceWaterSceneClassified(origin,direction,pixel,point,rgb,
                                        distance,confidence,steps,outcome);
    status = vec4(float(outcome),vec2(pixel),confidence);
    data = vec4(rgb, hit == (outcome==1) ? float(steps) : -1.0);
}
"""


def point(x,y,d):
    return ((x/96.-1.)*d,(y/96.-1.)*d,-d,1.)


def scene(kind):
    def plane(z):
        return (project((0.,0.,-z),PROJECTION)[1],0.,0.,1.)
    clear = (1.,0.,0.,1.)
    empty = (0.,)*4
    wall = kind!='empty'
    colors = [[WALL if wall else empty]*SIZE for _ in range(SIZE)]
    depths = [[plane(8.) if wall else clear]*SIZE for _ in range(SIZE)]
    opaque = [row[:] for row in depths]
    if kind=='side':
        # At +0.25 px, a positive diagonal from (a+.5,b+.5) through
        # (a+46.5,b+46.75) clips the side cell (a+22,b+23) near depth
        # 4/(1-22.5/92) = 5.295. Its center diagonal never visits that cell.
        for i,(a,b) in enumerate(LANES):
            x,y = a+22,b+23
            colors[y][x] = SIDE if i==1 else empty
            depths[y][x] = plane(5.26) if i==1 else clear
            opaque[y][x] = plane(5.26) if i<2 else clear
    return [('colortex5',colors,'RGBA16F'),('colortex6',depths,'R32F'),
            ('depthtex1',opaque,'R32F')]


LANES = ((16,16),(84,12),(14,84))


def cases(kind,budget):
    # Tuples hold a label, two view points, the expected result and the hit pixel.
    if kind=='side':
        for i,(a,b) in enumerate(LANES):
            for offset in (.25,0.,-.25):
                contact = offset>0 and i<2
                label = ('unknown','recorded','sky-gap')[i]+'/'+str(offset)
                yield (label, point(a+.5,b+.5,4.),point(a+46.5,b+46.5+offset,8.),
                       2 if contact and i==0 else 1,
                       (a+22,b+23) if contact else (a+46,b+46))
        return
    span = 46 if budget==64 else 86
    for a in (24.5,48.5,72.5):
        for sx in (1,-1):
            for sy in (1,-1):
                x,y = (a if sx==1 else SIZE-a),(a if sy==1 else SIZE-a)
                bx,by = x+sx*span,y+sy*span
                for axis in (0,1):
                    for eps in OFFSETS:
                        yield ('diagonal',point(x,y,4.),
                               point(bx+(eps if axis==0 else 0.),by+(eps if axis==1 else 0.),8.),
                               int(kind=='wall'), (int(bx),int(by)))
    if kind=='empty':
        return
    # With a late hit, the same wall should retain its intermediate weight.
    # An independent axis control matches the former one-cell-per-step trace.
    for dx,dy in ((1,0),(0,1),(1,1)):
        for label,n in [('fade',budget*7//8),('beyond',budget+5)]:
            for eps in (-.01,0.,.01):
                x,y = 32.5+n*dx,32.5+n*dy
                yield (label,point(32.5,32.5,4.),point(x,y+eps,8.),
                       int(label=='fade'),(int(x),int(y)))


def measure(runner,tree):
    digest = bind(tree)
    src = ('#version 330 compatibility\n'+glsl.expand(glsl.SHADERS/'lib/water_optics_settings.glsl')+
           '\n'+glsl.expand(glsl.SHADERS/'lib/water_screen_reflection.glsl')+PROBE)
    prepass = runner.pair('deferred1',dict(OPTIONS,WATER_TRACE_TILES=1))
    programs = {(b,t):runner.pair('composite1',dict(OPTIONS,WATER_TRACE_TILES=t,
                           WATER_REFLECTION_STEPS=b),src) for b in (64,128) for t in (0,1)}
    matrices = [('gbufferProjectionInverse','m4',matrix_uniform(INVERSE)),
                ('gbufferProjection','m4',matrix_uniform(PROJECTION))]
    summaries = {}
    for name in ('wall','side','empty'):
        tx = scene(name)
        tiles = runner.render('Depth tiles',prepass,SIZE//8,SIZE//8,tx,matrices[:1],storage='R32F')
        for b in (64,128):
            rays = list(cases(name,b))
            queries = [('rayFrom',[[r[1] for r in rays]],'RGBA32F'),
                       ('rayTo',[[r[2] for r in rays]],'RGBA32F')]
            def draw(t):
                textures = tx+queries+([('colortex10',tiles,'R32F')] if t else [])
                state = runner.render(name,programs[b,t],len(rays),1,textures,matrices,
                                      extra_targets=((1,1,'RGBA32F'),),capture_all=True)[0]
                data = list(struct.iter_unpack('<4f',Path(str(runner.last_output)+'.slot1').read_bytes()))
                require(len(state)==len(data)==len(rays),'Lost reflection records')
                return state,data
            result,info = draw(0)
            bounded,fast = draw(1)
            require(result==bounded,'Depth bounds changed hit or confidence')
            skips = 0
            counts = Counter()
            errors = []
            fade = []
            for i,(ray,hit,raw,opt) in enumerate(zip(rays,result,info,fast)):
                label,origin,target,expected,pixel = ray
                require(raw[:3]==opt[:3] and 0<=raw[3]<=b and
                        (raw==opt or (hit[0]==0 and opt[3]==0)),'Unexpected trace metadata')
                skips += raw!=opt
                counts[label.split('/')[0]+'-'+str(int(hit[0]))]+=1
                if label=='fade':
                    fade.append(hit[3])
                correct = hit[0]==expected
                if expected==1:
                    color = SIDE if label=='recorded/0.25' else WALL
                    correct &= hit[1:3]==pixel and raw[:3]==color[:3]
                    if label=='diagonal':
                        correct &= hit[3]==1.
                    if label=='fade':
                        correct &= 0.<hit[3]<1.
                else:
                    correct &= hit[3]==0. and raw[:3]==(0.,0.,0.)
                if not correct:
                    errors.append(i)
            if name=='empty':
                require(skips>0,'No depth-bound early exit')
            if fade:
                require(all(max(fade[i:i+3])==min(fade[i:i+3]) for i in (0,3)),
                        'Axis control changed under a small perturbation')
            entry = dict(rays=len(rays),failures=len(errors),counts=dict(counts),
                         first_failure=errors[:1],bound_skips=skips,fade_weights=fade)
            if name=='wall':
                entry['example']=[dict(offset=eps,status=result[i],steps=info[i][3])
                                  for i,eps in enumerate(OFFSETS[:3])]
                entry['ties'] = sum(result[i][0]==1 for i in range(0,len(rays)-18,len(OFFSETS)))
            print(name,b,len(errors),entry.get('example'),fade,flush=True)
            if name=='side':
                entry['contacts'] = {r[0]:v for r,v in zip(rays,result)}
            summaries[name+str(b)] = entry
    require(gpu.shader_digest()==digest,'Shaders changed during probe')
    return dict(shader_sha256=digest,scenes=summaries,tiles_matched=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    path = args.report.resolve()
    require(args.cxx and not path.exists() and all(t.resolve() not in path.parents
            for t in (args.shaders,args.baseline) if t), 'New output outside shader trees required')
    with tempfile.TemporaryDirectory(dir=path.parent,prefix='corner-') as tmp:
        with Sequence(Path(tmp),args.cxx) as runner:
            old = measure(runner,args.baseline) if args.baseline else None
            new = measure(runner,args.shaders)
    passed = all(s['failures']==0 for s in new['scenes'].values())
    if old:
        require(old['shader_sha256']!=new['shader_sha256'],'Two revisions needed')
        for b in ('64','128'):
            r = old['scenes']['wall'+b]
            require(r['counts'].get('diagonal-0',0)>=180 and r['ties']>15,
                    'Did not reproduce diagonal dropouts')
            fixed = new['scenes']['wall'+b]
            require(fixed['counts'].get('diagonal-1')==216 and fixed['counts'].get('beyond-0')==9,
                    'Wall or out-of-range controls changed')
            require(fixed['fade_weights'][:6]==r['fade_weights'][:6], 'Axial fade changed')
            for lane in ('unknown','recorded'):
                key = lane+'/0.25'
                require(old['scenes']['side'+b]['contacts'][key]==new['scenes']['side'+b]['contacts'][key],
                        'Side cell changed '+lane)
            f = new['scenes']['wall'+b]['fade_weights']
            require(max(f[-3:])==min(f[-3:]),'Diagonal fade changed at an exact tie')
    report = dict(ok=passed,shader_sha256=new['shader_sha256'],scope=__doc__,graphics=runner.gl,
                  size=[SIZE,SIZE],fov=90.,depth=8.,offsets_px=OFFSETS,
                  codes=['unresolved','hit','occluded','invalid'],before=old,after=new)
    gpu.write_text(path,json.dumps(report,indent=2,allow_nan=False)+'\n')
    require(passed,'Unexpected hits or misses')


if __name__=='__main__':
    main()
