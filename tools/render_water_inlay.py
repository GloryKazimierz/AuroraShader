"""Replay the same refracted stone inlay on two versions of composite1 and final.

The depth pair is a flat pool. Authored linear radiance, analytical slopes
and a fixed camera isolate filtering. No game assets or frame history.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_motion import FPS, verify_apng, write_apng
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_transport import render_resolve, slab_scene

W,H = 160,104
CROP = 128,72
SIZE = 824,354
FRAMES = 2*FPS
OPTIONS = dict(WATER_REFRACTION=1,WATER_FOAM=0,FOG_ENABLED=0,SKY_STYLE=0,
               WATER_REFLECTION_STRENGTH=0.,WATER_CELESTIAL_GLINT=0,WATER_SCREEN_REFLECTIONS=0)


def inlay(x,z):
    """A stylized compass in brass and enamel, centered on the underwater ray."""
    radius = math.hypot(x,z)
    angle = math.atan2(z,x)
    u,v = sorted((abs(x),abs(z)))
    a,b = sorted((abs(x-z)/math.sqrt(2),abs(x+z)/math.sqrt(2)))
    rim = min(abs(radius-r) for r in (1.04,1.19,1.44))
    brass = (2.4,.92,.19)
    mint = (.16,1.32,1.09)
    tile = .84+.13*math.sin(34*math.floor(x*3)+16*math.floor(z*3))
    if radius<.14:
        return (4.,2.,.65)
    if u*4.8+v<1.4:
        return brass if x*z<0. else (1.3,.37,.07)
    if a*4.5+b<1.03:
        return mint if abs(x)>abs(z) else (.035,.40,.41)
    if rim<.028 or (1.18<radius<1.44 and math.cos(angle*32)>.72):
        return brass if radius<1.18 else mint
    if radius>1.48:
        k = abs(x)-2.17
        band = abs(abs(k)+abs(z)-.47)
        if band<.05 or abs(abs(z)-1.25)<.03:
            return brass
        if abs(k)*.85+abs(z)<.31:
            return mint
        if min(abs(abs(x)-1.6),abs(abs(x)-2.76))<.03 and abs(z)<1.25:
            return (.09,.72,.79)
    scale = tile*(.34 if min((x*3)%1,(z*3)%1)<.07 else 1.)
    return tuple(scale*t for t in ((.025,.13,.22) if radius>1.48 else (.016,.047,.093)))


def pool():
    scene = slab_scene(W,H,2.,65.,block=.5,sun_cosine=.7)
    inputs = scene['textures']
    for j,row in enumerate(scene['back']):
        for i,p in enumerate(row):
            x = p[0]
            z = bench.dot(p,scene['model'][2])+2.535
            light = inlay(x,z)
            inputs['colortex5'][j][i] = light+(1.,)
            inputs['colortex0'][j][i] = tuple(.46*q for q in light)+(1.,)
            inputs['colortex9'][j][i] = (.75 if x+.55*z>-.5 else .125,0.,0.,1.)
    return scene


def waves(scene,index):
    phase = math.tau*index/FRAMES
    _,c,s = scene['up']
    record = scene['textures']['colortex7']
    for j,row in enumerate(scene['front']):
        for i,p in enumerate(row):
            x,z = p[0],bench.dot(p,scene['model'][2])
            # Periodic height derivatives in world space. All frames close
            # after 2s. No history is accumulated and the camera is fixed.
            a = .087*math.cos(3.*x+5.*z-phase)
            b = .063*math.sin(7.*x-3.*z+2.*phase)
            f = .019*math.cos(11.*x+14.*z-3.*phase)
            dx,dz = .6*a+b+.786*f,a-3.*b/7.+f
            normal = bench.unit((dx,c-s*dz,s+c*dz))
            record[j][i] = normal+(record[j][i][3],)


def background():
    ink,muted=(227,244,249),(163,187,201)
    text = [(20,11,15,600,(89,229,207),'A U R O R A    /    W A T E R    L A B','Segoe UI'),
            (20,38,23,600,ink,'Nearest sample','Segoe UI'),
            (420,38,23,600,ink,'Filtered refraction','Segoe UI'),
            (219,43,16,400,muted,'单点取色','Microsoft YaHei UI'),
            (660,43,16,400,muted,'折射过滤','Microsoft YaHei UI'),
            (20,308,15,400,muted,'2 m pool   /   Identical waves   /   3× crop   /   OpenGL','Segoe UI'),
            (504,307,15,400,muted,'水底镶嵌图案    ·    合成场景    ·    非游戏截图','Microsoft YaHei UI')]
    return typeset(*SIZE,text,(9,25,37))


def render(runner,trees):
    field = pool()
    hashes = {name:bind(tree) for name,tree in trees.items()}
    require(len(set(hashes.values()))==2,'Two distinct trees required')
    plates,stats,previous = [],{},{}
    bg = background()
    for index in range(FRAMES):
        waves(field,index)
        canvas = list(map(bytearray,bg))
        for column,(name,tree) in enumerate(trees.items()):
            bind(tree)
            hdr = render_resolve(runner,field,OPTIONS)
            raw = runner.render('Display',runner.pair('final'),W,H,[('colortex0',hdr,'RGBA32F')])
            require(bench.finite_image(raw) and bench.finite_image(hdr),'Nonfinite replay')
            pixels = bench.display_rows([row[16:W-16] for row in raw[16:H-16]])
            flat = bytes(v for row in pixels for p in row for v in p)
            entry = stats.setdefault(name,dict(display_hashes=[],channel_steps_above_64=[]))
            entry['display_hashes'].append(hashlib.sha256(flat).hexdigest())
            if index:
                entry['channel_steps_above_64'].append(sum(abs(a-b)>64 for a,b in zip(flat,previous[name])))
            previous[name] = flat
            for j,row in enumerate(pixels):
                stripe = bytes(v for p in row for _ in range(3) for v in p)
                left = 3*(20+400*column)
                for repeat in range(3):
                    canvas[78+3*j+repeat][left:left+len(stripe)] = stripe
        plates.append(b''.join(b'\0'+r for r in canvas))
        print('frame',index+1,flush=True)
    require(hashes=={name:bind(tree) for name,tree in trees.items()},'Input changed')
    totals = {k:sum(row['channel_steps_above_64']) for k,row in stats.items()}
    require(all(len(set(row['display_hashes']))==FRAMES for row in stats.values()),'Frozen animation')
    require(totals['before']>totals['after']>0,'Lost motion or no reduction in large steps')
    return plates,dict(ok=True,scope=__doc__,baseline_sha256=hashes['before'],shader_sha256=hashes['after'],
                       graphics=runner.gl,frames=FRAMES,fps=FPS,crop=CROP,totals=totals,series=stats)


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--animation',type=Path,required=True)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    require(not args.report.exists() and not args.animation.exists(),'Use fresh outputs')
    with tempfile.TemporaryDirectory(dir=gpu.ROOT.parent,prefix='aurora-inlay-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            frames,data = render(runner,dict(before=args.baseline,after=args.shaders))
    write_apng(args.animation,frames,*SIZE)
    verify_apng(args.animation,frames,*SIZE)
    data['apng_sha256'] = hashlib.sha256(args.animation.read_bytes()).hexdigest()
    gpu.write_text(args.report,json.dumps(data,indent=2,allow_nan=False)+'\n')
    print(data['totals'])


if __name__=='__main__':
    main()
