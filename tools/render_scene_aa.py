"""Subpixel pan across a synthetic alpine footbridge using the actual final pass.

One 5x raster, five camera phases. Reference pixels average 25 linear HDR
samples before the same unfiltered display transform. No Minecraft input.
"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
from random import Random
import shutil
from tempfile import TemporaryDirectory

import render_water_bench as bench
from render_water_shore_breakup import bind
from render_water_shore_scale import typeset
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require


W, H, S = 512, 288, 5
WIDTH, HEIGHT = (W+1)*S, (H+1)*S
SUN = (297, 111)
# Fixed-point linear RGB in independent lanes. Every primitive has constant
# radiance. This keeps the shared high-resolution raster and box sums small.
UNIT, BITS = 8192, 22
MASK = (1<<BITS)-1


def rgb(code):
    def linear(v):
        v /= 255.
        return round(UNIT*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4))
    return sum(linear((code>>shift)&255) << (i*BITS) for i,shift in enumerate((16,8,0)))


def mix(a,b,t):
    out = 0
    for shift in (0,BITS,2*BITS):
        p,q = (a>>shift)&MASK,(b>>shift)&MASK
        out |= round(p+(q-p)*t)<<shift
    return out


def valley():
    """Draw in top-left pixel coordinates. All random detail is world-fixed."""
    rng = Random(7108)
    sky = [(0,0x1b2258),(41,0x644b99),(83,0xeb849c),(130,0xffc181),
           (158,0xffdfac),(159,0xe79391),(201,0x684c80),(290,0x142247)]
    raster = []
    for y in range(HEIGHT):
        v = (y+.5)/S
        for (lo,a),(hi,b) in zip(sky,sky[1:]):
            if v<hi:
                raster.append([mix(rgb(a),rgb(b),(v-lo)/(hi-lo))]*WIDTH)
                break

    def polygon(c,*points):
        # Even-odd scan conversion with half-open edges at subpixel centers.
        lines = {}
        for (x,y),(u,v) in zip(points,points[1:]+points[:1]):
            if y>v:
                x,y,u,v = u,v,x,y
            lo,hi = max(0,math.ceil(y*S-.5)),min(HEIGHT,math.ceil(v*S-.5))
            if hi<=lo:
                continue
            slope = (u-x)/(v-y)
            for j in range(lo,hi):
                i = math.ceil(x*S+(j+.5-y*S)*slope-.5)
                lines.setdefault(j,[]).append(min(max(0,i),WIDTH))
        for j,cuts in lines.items():
            cuts.sort()
            for a,b in zip(cuts[::2],cuts[1::2]):
                raster[j][a:b] = [c]*(b-a)

    def line(c,w,x,y,u,v):
        s = .5*w/math.hypot(x-u,y-v)
        a,b = s*(y-v),s*(u-x)
        polygon(c,(x+a,y+b),(u+a,v+b),(u-a,v-b),(x-a,y-b))

    def disc(c,x,y,r):
        angles = [i*math.pi/32 for i in range(64)]
        polygon(c,*[(x+r*math.cos(a),y+r*math.sin(a)) for a in angles])

    def glow(c,x,y,r):
        for j in range(max(0,int((y-r)*S)),min(HEIGHT,int((y+r)*S))):
            t = 1.-(((j+.5)/S-y)/r)**2
            if t<=0:
                continue
            h = math.sqrt(t)*r
            for i in range(max(0,round((x-h)*S)),min(WIDTH,round((x+h)*S))):
                k = t-(((i+.5)/S-x)/r)**2
                raster[j][i] += mix(0,c,k**4)

    for _ in range(142):
        x,y = rng.uniform(1,W),rng.uniform(1,70)
        c = mix(rgb(0xffdbc4),rgb(0xa3b8ff),rng.random())
        disc(c,x,y,rng.uniform(.18,.7))
    for x,y in ((103,23),(235,47),(390,26),(466,11)):
        for dx,dy in ((1.8,0),(0,3.2)):
            line(rgb(0xffe6c4),1.03,x-dx,y-dy,x+dx,y+dy)
        glow(rgb(0x634468),x,y,9)
    for _ in range(36):
        x,y = rng.uniform(-35,W),rng.uniform(34,116)
        w = rng.uniform(14,96)
        h = rng.uniform(.7,5)
        c = mix(rgb(0x794e93),rgb(0xff9969),(y-34)/82)
        polygon(c,(x,y),(x+w*.32,y-h),(x+w*.55,y-h*.77),(x+w,y-2),(x+w*.45,y+1))
        line(mix(c,rgb(0xffbd86),.43),.65,x+w*.45,y+1,x+w-1,y-2)
    glow(rgb(0xff9f51),*SUN,103)
    glow(rgb(0xe39e53),*SUN,44)
    disc(rgb(0xffedcb)*3,*SUN,14)

    # Broken ridges with distinct warm and shaded facets.
    for ridge,dusk,face in [
        ([(0,92),(81,55),(131,104),(174,67),(195,88),(213,78),(285,143),
          (343,87),(363,102),(437,57),(515,115)],0xa45c87,0xef8777),
        ([(0,111),(43,79),(66,102),(114,85),(160,128),(193,120),(272,148),
          (312,139),(370,106),(398,123),(488,84),(515,106)],0x64477d,0xb86188),
        ([(0,120),(89,135),(115,121),(166,146),(211,142),(264,155),
          (312,151),(388,130),(425,138),(486,111),(515,121)],0x41386b,0x89527e)]:
        for (x,y),(u,v) in zip(ridge,ridge[1:]):
            sunward = (x<SUN[0]) == (y<v)
            base = rgb(face if sunward else dusk)
            bottom = (x+(u-x)*.33+11,158)
            points = [(x,y)]
            for i in range(1,14):
                t = i/14.
                points.append((x+t*(u-x),y+t*(v-y)+rng.uniform(-2.7,2.7)))
            points.append((u,v))
            polygon(base,*points,(u,159),(x,159))
            for p,q in zip(points,points[1:]):
                polygon(mix(base,rgb(0x4d315e),rng.random()*.25),p,q,bottom)
                if p[1]<85 and sunward:
                    polygon(rgb(0xffcfad),p,q,(q[0]-rng.random()*6,q[1]+rng.random()*8))
    for i in range(1100):
        x,y = rng.uniform(0,W),rng.uniform(159,H)
        w = rng.uniform(2,9)*(y-125)/40
        c = mix(rgb(0xce6d84),rgb(0x25284b),(y-159)/130)
        if abs(x-SUN[0])<rng.random()*(y-128)*.56:
            c = mix(rgb(0xffbf79),rgb(0xe55869),rng.random())
        line(c,rng.uniform(.3,1.5),x-w*.5,y,x+w*.5,y+rng.uniform(-.72,.72))

    ink,shade = rgb(0x110f24),rgb(0x2f2447)
    fire,amber = rgb(0xffda86)*2,rgb(0xf77544)

    def pine(x,y,h,c):
        line(c,max(.5,h*.048),x,y-h,x,y)
        for k in range(6):
            w = (.045+k*.03)*h
            v = y-h*(.83-k*.135)
            for sign in (-1,1):
                u = x+sign*w*rng.uniform(.68,1.26)
                polygon(c,(x,v-h*.25),(u,v),(x+(u-x)*.51,v-.026*h),
                        (u,v+h*.065),(x,v+h*.013))

    for side in (-1,1):
        for i in range(118):
            d = rng.uniform(22,276)
            x,y = 261+side*d,160-d*.076
            pine(x,y,rng.uniform(.035,.17)*d,rgb(0x392e58))
        polygon(rgb(0x302855),(261+side*21,160),(261+side*276,132),
                (261+side*276,171))
    for x,y,h in ((350,179,6),(398,188,10),(461,208,13)):
        for _ in range(80):
            u,v = rng.gauss(x,h*.75),rng.uniform(y,y+3.7*h)
            line(amber if rng.random()>.47 else fire,.82,u,v,u+rng.uniform(.4,5),v+.16)
    polygon(ink,(313,169),(366,153),(520,150),(520,218),(446,198),(438,189),(376,185),(370,178))
    for x,y,h in ((350,170,27),(395,178,47),(455,190,66)):
        # Gables, a receding side wall, eaves and crossed window bars.
        w = h*.36
        polygon(shade,(x-w,y),(x-w,y-h*.55),(x,y-h),(x+w,y-h*.55),(x+w,y))
        polygon(ink,(x+w,y),(x+w,y-h*.55),(x+2*w,y-h*.65),(x+2*w,y-h*.1))
        polygon(rgb(0x79395c),(x,y-h),(x+w,y-h*1.07),(x+w*2.25,y-h*.54),(x+w*1.22,y-h*.45))
        for d in (0,.34,.68,1.):
            line(shade,h*.03,x+w*d,y-h*(1.+.07*d),x+w*(1.22+d),y-h*(.45+.07*d))
        for s in (-1,1):
            line(ink,.097*h,x,y-h,x+s*w*1.24,y-h*.45)
            line(amber,.9,x,y-h*1.045,x+s*w*1.24,y-h*.495)
        for dx in (-.53,.53,1.5):
            u = x+dx*w
            v = y-h*(.28 if dx<1 else .37)
            line(fire,w*.44,u,v-h*.111,u,v+h*.111)
            line(shade,.93,u-w*.25,v,u+w*.25,v)
            line(shade,.93,u,v-h*.12,u,v+h*.12)
            glow(rgb(0xad4312),u,v,w*.69)
        disc(fire,x,y-h*.62,h*.058)
        glow(rgb(0x9e3c28),x,y-h*.62,h*.19)
    for x,h in ((4,197),(60,112),(84,72),(31,163),(497,156),(522,208)):
        pine(x,209,h,ink)
    polygon(ink,(0,155),(54,163),(94,198),(141,211),(93,255),(0,281))

    # The deck tapers toward the far bank. Thin diagonal braces, railings,
    # highlights and hanging lights deliberately span different edge slopes.
    def point(t,k=0.):
        return (10+404*t,292-119*t+k*(1.-.72*t))

    for i in range(13):
        a,b = i/13,(i+1)/13
        u,v = point(a)
        x,y = point(b)
        thick = 1-.72*a
        if i%3==0:
            line(ink,12*thick,u,v-4,u,300)
            line(shade,3*thick,u+4*thick,v,u+4*thick,300)
        polygon(shade,(u,v),(x,y),point(b,11),point(a,11))
        line(ink,2*thick,u,v,*point(a,12))
        line(ink,4*thick,u,v,*point(a,-43))
        line(ink,2.4*thick,u,v,*point(b,-28))
        line(ink,1.35*thick,*point(a,-28),x,y)
        line(rgb(0xbd6066),.85*thick,u+1,v,*point(b,-30))
    for k,weight,c in ((10,4,ink),(0,6,ink),(-6,1.27,amber),(-28,2,ink),(-38,3.7,ink),(-40,1.1,amber)):
        line(c,weight,*point(0,k),*point(1,k))
    for a in (0.,3/13,6/13,9/13,1.):
        x,y = point(a,-106)
        h = 1.-a*.72
        line(ink,6*h,x,y+5,*point(a))
        line(rgb(0x82445c),h,x+2*h,y+5,x+2*h,y+104*h)
        line(ink,4*h,x-8*h,y+10*h,x+15*h,y+10*h)
        line(ink,1.6*h,x+13*h,y+10*h,x+13*h,y+20*h)
        line(ink,13*h,x+13*h,y+16*h,x+13*h,y+33*h)
        line(fire,9*h,x+13*h,y+18*h,x+13*h,y+31*h)
        glow(rgb(0xc74c10),x+13*h,y+24*h,29*h)
        if a:
            u,v = previous
            for i in range(1,13):
                t = i/12
                p,q = previous
                previous = (u+t*(x-u),v+t*(y-v)+t*(1-t)*h*99)
                line(ink,1.5,p,q,*previous)
        previous = (x,y)
    # The largest possible box sum in any lane must fit before unpacking.
    require(all(max((v>>i)&MASK for row in raster for v in row)*S*S<=MASK
                for i in (0,BITS,2*BITS)),'Box sum overflow')
    return raster


def samples(raster,phase):
    """Center samples and co-located S by S radiometric averages."""
    def decode(c,n):
        return (c&MASK)/n, ((c>>BITS)&MASK)/n, (c>>(2*BITS))/n, 1.
    single,reference = [],[]
    for y in reversed(range(phase,phase+H*S,S)):
        block = raster[y:y+S]
        single.append([decode(p,UNIT) for p in block[S//2][phase+S//2:phase+W*S:S]])
        reference.append([decode(sum(sum(row[x:x+S]) for row in block),UNIT*S*S)
                          for x in range(phase,phase+W*S,S)])
    return single,reference


REGIONS = dict(full=(0,0,W,H),cables=(153,160,312,236),stars=(93,10,258,50),
               gables=(333,112,460,171),needles=(20,49,92,151))


def measure(values,reference,previous,region):
    """RMSE on display luma. Assess detail against the reference gradient."""
    x0,y0,x1,y1 = region
    n = (x1-x0)*(y1-y0)
    errors = motion = detail = detail_ref = gradients = 0.
    for j in range(y0,y1):
        for i in range(x0,x1):
            idx = j*W+i
            delta = values[idx]-reference[idx]
            errors += delta*delta
            if previous:
                motion += (delta-previous[idx])**2
            for step in ((1,) if i+1<x1 else ()) + ((W,) if j+1<y1 else ()):
                g = values[idx]-values[idx+step]
                r = reference[idx]-reference[idx+step]
                gradients += (g-r)**2
                detail += g*g
                detail_ref += r*r
    pairs = 2*n-(x1-x0)-(y1-y0)
    return dict(rmse=math.sqrt(errors/n),gradient_rmse=math.sqrt(gradients/pairs),
                gradient_ratio=math.sqrt(detail/detail_ref),
                step_rmse=math.sqrt(motion/n) if previous else None)


def luma(frame):
    return [.2126*r+.7152*g+.0722*b for row in reversed(frame) for r,g,b,_ in row]


def summary(frames):
    # Each region has the same sample count at every phase. Pool all its
    # pixels, gradient pairs and signed error steps across the pan.
    def pooled(mode,region):
        values = [f['scores'][mode][region] for f in frames]
        result = {}
        for metric in values[0]:
            data = [s[metric] for s in values if s[metric] is not None]
            result[metric] = math.sqrt(sum(x*x for x in data)/len(data))
        return result
    return {m:{name:pooled(m,name) for name in REGIONS} for m in (0,1,2)}


def plate(dest,images,stats):
    """Native panels with the same nearest-neighbor 4x detail below each."""
    bg,mint,warm = (14,17,35),(130,231,219),(255,179,138)
    white,muted = (248,244,253),(176,188,218)
    labels,panels = [],[]
    def text(x,y,size,content,ink=white,font='Segoe UI',weight=600):
        labels.append((x,y,size,weight,ink,content,font))
    zh = 'Microsoft YaHei UI'
    text(24,14,18,'A U R O R A    /    S C E N E    A A',mint)
    text(24,38,33,'Dusk crossing')
    text(253,44,24,'暮色索桥',white,zh)
    text(550,18,18,'OpenGL    /    Synthetic valley    /    4× detail',muted)
    text(550,46,16,'合成测试场景，非游戏截图。每幅下方为同一局部放大 4 倍。',muted,zh)
    names = ['0    Off      关闭','1    Balanced      均衡','2    Fine      精细','5 × 5    Reference      参考']
    for i,(key,frame) in enumerate(images.items()):
        x,y = 24+(i%2)*528,117+(i//2)*470
        text(x,y-31,18,names[i],(warm,mint,mint,white)[i],zh)
        if key!='ref':
            text(x+322,y-29,18,f"RMSE   {stats[key]['full']['rmse']:.6f}",muted,'Consolas')
        else:
            text(x+322,y-29,17,'25 samples per pixel',muted)
        panels.append((x,y,frame))
    text(24,1025,17,'RMSE over five camera offsets    /    Display luma    /    512 × 288',muted)
    text(24,1053,16,'误差按五个亚像素位置的全屏显示亮度计算。参考图先在线性光下平均，再执行相同的色调映射。',muted,zh)
    board = typeset(1088,1096,labels,bg)
    for x,y,frame in panels:
        for j,row in enumerate(frame):
            board[y+j][x*3:(x+W)*3] = b''.join(map(bytes,row))
        for j,row in enumerate(frame[149:181]):
            detail = b''.join(bytes(c)*4 for c in row[278:406])
            for k in range(4):
                board[y+H+4+j*4+k][x*3:(x+W)*3] = detail
    bench.png(dest,[list(zip(r[::3],r[1::3],r[2::3])) for r in board])


def render(runner,dest):
    raster = valley()
    pairs = {mode:runner.pair('final',dict(SCENE_AA=mode)) for mode in (0,1,2)}
    def draw(data,mode):
        image = runner.render('valley',pairs[mode],W,H,[('colortex0',data,'RGBA32F')])
        require(bench.finite_image(image) and all(p[3]==1. for row in image for p in row),
                'Non-finite display or changed alpha')
        return image
    frames,previous,files = [],{},{}
    poster = {}
    for k in range(S):
        center,mean = samples(raster,k)
        images = {mode:draw(center,mode) for mode in pairs}
        images['ref'] = draw(mean,0)
        reference = luma(images['ref'])
        scores = {}
        for mode in pairs:
            values = luma(images[mode])
            scores[mode] = {name:measure(values,reference,previous.get(mode),rect)
                            for name,rect in REGIONS.items()}
            previous[mode] = [a-b for a,b in zip(values,reference)]
        frames.append(dict(offset_pixels=[k/S,k/S],scores=scores))
        print(k,[round(scores[m]['full']['rmse'],6) for m in pairs],flush=True)
        if k in (0,S-1):
            for label,img in images.items():
                path = dest/f'valley-{k}-{label}.png'
                rows = bench.display_rows(img)
                bench.png(path,rows)
                if k==0:
                    poster[label] = rows
                files[path.name] = sha256(path.read_bytes()).hexdigest()
    stats = summary(frames)
    path = dest/'valley.png'
    plate(path,poster,stats)
    files[path.name] = sha256(path.read_bytes()).hexdigest()
    return dict(frames=frames,files=files,aggregate=stats,
                coordinates='Offsets and half-open regions in pixels from the top left.',
                metrics='Rec.709 luma of unquantized display RGB. RMSE against the 25-sample reference. '
                        'Step RMSE compares signed frame differences against reference differences. '
                        'Gradient RMSE uses right and down pixel pairs inside each region. '
                        'Gradient ratio compares RMS gradients to reference, pooled as RMS across phases.')


def main(sequence=Sequence):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    parser.add_argument('--cxx',default=shutil.which('g++'))
    args = parser.parse_args()
    dest = args.output.resolve()
    saved = gpu.SHADERS
    require(not dest.exists() and saved not in dest.parents and args.shaders.resolve() not in dest.parents,
            'Choose a new output directory outside shaders')
    dest.mkdir()
    try:
        digest = bind(args.shaders)
        with TemporaryDirectory(dir=dest,prefix='vista-') as tmp:
            with sequence(Path(tmp),args.cxx) as runner:
                result = render(runner,dest)
                result.update(ok=True,scope=__doc__,gl=runner.gl,shader_sha256=digest,
                              size=[W,H],samples_per_pixel=S*S,regions_xyxy=REGIONS)
        require(digest==bind(args.shaders),'Shader inputs changed')
    finally:
        bind(saved)
    gpu.write_text(dest/'report.json',json.dumps(result,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
