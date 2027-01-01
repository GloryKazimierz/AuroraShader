"""Synthetic End islands and a ceiling vault through production deferred and final.

Positive scene Z is camera distance along the optical axis. The CPU fixture
rasterizes textured boxes into color, surface and depth inputs. The OpenGL
draws run the pack's fog and display transforms. No Minecraft world capture.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from random import Random
import shutil
from tempfile import TemporaryDirectory

from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import render_water_bench as bench
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_dimension_fog import bindings, category, OPTIONS, TARGETS
from validate_iris_water_patch import archived_tree


W,H = 512,288
FOCAL = W/2
INV = bench.inverse_matrix(bench.perspective_matrix(math.degrees(2*math.atan(H/W)),W/H,1.,512.))


def landscape(ceiling):
    rng = Random(156)
    depth = [[512.]*W for _ in range(H)]
    rgb = []
    for j in range(H):
        t = j/H
        c = (.115,.017,.003) if ceiling else (.006,.002,.019)
        band = math.exp(-7*abs(t-.5))
        row = []
        for _ in range(W):
            star = not ceiling and rng.random()<.0011
            row.append(tuple(v*(1.+3*band)+.35*star for v in c)+(1.,))
        rgb.append(row)
    # Project the box first. Intersect only pixels in the projected bounds.
    def intervals(a,b,center):
        for v in range(center*2):
            s = (v+.5-center)/FOCAL
            yield (a/s,b/s) if s>0 else (b/s,a/s)
    def box(x,y,z,w,h,d,color):
        xs = list(intervals(x,x+w,W//2))
        ys = list(intervals(y,y+h,H//2))
        cols = [(i,a,b) for i,(a,b) in enumerate(xs) if b>=z and a<=z+d]
        for j,(c,e) in enumerate(ys):
            if e<z or c>z+d:
                continue
            for i,a,b in cols:
                t = max(a,c,z)
                if t>=depth[j][i] or t>min(b,e,z+d):
                    continue
                depth[j][i] = t
                # Deterministic block grain in world coordinates, with a
                # lighter top and darker underside. No time-varying inputs.
                u = math.floor(t*(i+.5-W*.5)/FOCAL)
                v = math.floor(t*(j+.5-H*.5)/FOCAL)
                noise = (u*257+v*137+math.floor(t)*17) & 255
                k = (.87+.26*(((noise*noise+noise*13)%251)/251.))
                k *= (.63 if t==a else (1.55 if j<H/2 else .46) if t==c else 1.)
                rgb[j][i] = tuple(ch*k for ch in color)+(1.,)
    rock = (.066,.025,.024) if ceiling else (.45,.38,.23)
    brick = (.034,.018,.035) if ceiling else (.105,.042,.18)
    trim = (.22,.071,.024) if ceiling else (.36,.20,.60)
    light = (3.,.43,.034) if ceiling else (.37,1.4,1.8)
    if ceiling:
        box(-360,-24,2,720,1,350,(2.6,.23,.017))
        box(-360,70,2,720,25,350,rock)
        for i in range(115):
            z = rng.randrange(15,295)
            r = rng.randint(3,16)
            x = rng.randrange(-z,z)
            h = rng.randrange(0,55) if abs(x)>r+15 else -rng.randrange(8,20)
            box(x,-24,z,r,h+24,r,rock)
            box(x,71-rng.randrange(8,50),z,r,54,r,rock)
            if i%6==2 and abs(x)>r+15:
                box(x+.5,-23,z-.5,1.4,85,1.4,light)
    else:
        for i in range(56):
            z = rng.randrange(34,332)
            x = rng.randrange(-z,z)
            if abs(x)<z*.18:
                continue
            y = rng.randint(-42,30)
            r = rng.randint(6,28)
            for layer in range(4):
                w = r*(1.-layer*.21)
                box(x-w*.5,y-layer*4,z,r if not layer else w,4,w,rock)
            if i%3==0:
                box(x-1,y+4,z+r*.5,2,15,2,brick)
                box(x-1.5,y+19,z+r*.5,3,2,3,light)
    # Viaduct, lamp posts and nested stepped arches provide known near,
    # midrange and far features, shared by the two lighting treatments.
    box(-4,-5,1,8,3,221,brick)
    for side in (-4,3):
        box(side,-2,1,1,.27,200,trim)
        for z in (6,13,22,34,50,69,93,123,160):
            box(side,-2,z,1,2.25,1,brick)
            box(side+.15,.25,z+.15,.7,.76,.7,light)
            box(side,1,z,1,.24,1,trim)
    for z,s in ((44,1.),(102,1.9),(195,3.)):
        box(-13*s,-26*s,z,26*s,24*s,15*s,rock)
        for side in (-9,5):
            box(side*s,-2*s,z,4*s,19*s,4*s,brick)
            box((side+.8)*s,2*s,z-.05,2.4*s,9*s,.4,trim)
            box((side+1.6)*s,4*s,z-.1,.8*s,6*s,.2,light)
        for k in range(4):
            half = (5.-k)*s
            box(-half,(12+k)*s,z,half*2,s,4*s,brick)
        box(-10*s,16*s,z,20*s,1*s,4*s,trim)
        box(-.6*s,13*s,z-.2,1.2*s,3*s,1.,light)
    # High skylight makes the old End solar tint visible in the control.
    levels = [[(1.,0.,0.,1.) if ceiling else (0.,1.,0.,1.)]*W for _ in range(H)]
    surfaces = [[(.5,1.,.5,float(z<512.)) for z in row] for row in depth]
    ztex = [[(bench.f32((1.-1./z)*512/511),0.,0.,1.) for z in row] for row in depth]
    return [('colortex0',rgb,'RGBA32F'),('colortex1',surfaces,'RGBA32F'),('colortex2',levels,'RGBA32F'),
            ('depthtex1',ztex,'R32F'),('depthtex2',ztex,'R32F')]


def render(runner,trees,dest,ceiling):
    name = 'vault' if ceiling else 'islands'
    tex = landscape(ceiling)
    end = 1-ceiling
    u = [v for v in bindings(ceiling=ceiling,sky=end,access=240*end) if v[0]!='gbufferProjectionInverse']
    u += [('gbufferProjectionInverse','m4',bench.matrix_uniform(INV)),('shadowLightPosition','f3',(0,1,0))]
    output = {}
    for label,tree in trees.items():
        bind(tree)
        hdr = runner.render(name,runner.pair('deferred',OPTIONS),W,H,tex,
                            u+category(label=='candidate',end),extra_targets=TARGETS)
        frame = runner.render(name+' final',runner.pair('final',OPTIONS),W,H,[('colortex0',hdr,'RGBA32F')])
        require(bench.finite_image(hdr) and bench.finite_image(frame),'Non-finite image')
        path = dest/f'fog-{name}-{label}.png'
        bench.png(path,bench.display_rows(frame))
        output[path.name] = sha256(path.read_bytes()).hexdigest()
        if label=='baseline':
            reference = hdr
    changed = 0
    for j,row in enumerate(hdr):
        for i,p in enumerate(row):
            old = reference[j][i]
            if old!=p:
                z = tex[3][1][j][i][0]
                require(old[3]==p[3] and z<1.,'Changed sky or alpha')
                changed += 1
    require(changed>1000,'Missing atmosphere')
    print(name,changed,flush=True)
    return dict(files=output,changed_hdr_pixels=changed,hasSkylight=end,hasCeiling=ceiling,auroraEndBiome=end)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    refs = parser.add_mutually_exclusive_group(required=True)
    refs.add_argument('--reference',help='Git revision with previous shaders')
    refs.add_argument('--previous',type=Path,help='Previous shaders directory')
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    saved = gpu.SHADERS
    require(not dest.exists() and saved not in dest.parents and args.shaders.resolve() not in dest.parents,
            'Need fresh output outside shaders')
    if args.previous:
        require(args.previous.resolve() not in dest.parents,'Output inside reference shaders')
    dest.mkdir()
    try:
        with TemporaryDirectory(dir=dest,prefix='gallery-') as tmp:
            scratch = Path(tmp)
            previous = args.previous
            revision = None
            if args.reference:
                revision,folder = archived_tree(scratch,args.reference)
                previous = folder/'shaders'
            trees = dict(baseline=previous,candidate=args.shaders)
            digests = {k:bind(v) for k,v in trees.items()}
            with sequence(scratch,args.cxx) as runner:
                results = {name:render(runner,trees,dest,ceiling) for ceiling,name in enumerate(('islands','vault'))}
                result = dict(ok=True,scope=__doc__,gl=runner.gl,size=[W,H],reference_commit=revision,
                              shader_sha256=digests,scenes=results)
            require(digests=={k:bind(v) for k,v in trees.items()},'Inputs changed')
    finally:
        bind(saved)
    gpu.write_text(dest/'report.json',json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
