"""Reflect the synthetic lantern wall using the native downslope ripple field.

A fixture puts the plane on an orthonormal slope, evaluates waterFlowFrame,
then rotates the perturbed normals back to the level window test. No wind or
water mesh simulation. composite1 and final are unmodified production shaders.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

import compile_glsl as glsl
import render_water_ray_budget as wall
from render_water_shore_breakup import bind
from render_water_shore_sequence import Sequence
import validate_gpu as gpu
from validate_gpu import require
from validate_gpu_water_diagonal import IDENTITY

TIMES = (49.5,50.,50.5)
FIELD = """
layout(location=0) out vec4 water;
void main() {
    // Undo the camera roll. The level plane is sqrt(2) below the camera.
    vec2 xy = gl_FragCoord.xy - 160.0;
    vec2 grid = 0.5 * vec2(xy.x-xy.y,xy.x+xy.y);
    float z = 256.0/min(-1.0,grid.y);
    float x = -1.41421356*grid.x*z/256.0;
    vec2 slope = normalize(vec2(-2.,-1.)) * 0.176776695;
    vec3 n = normalize(vec3(slope.x,1.,slope.y));
    vec3 right = normalize(vec3(1.,-slope.x,0.));
    vec3 back = cross(right,n);
    vec3 p = x*right + z*back;
    vec3 dx = dFdx(p), dy = dFdy(p);
    vec3 ripple;
    float side;
    water = vec4(0.);
    if (grid.y>=-32.0) return;
    if (!waterFlowFrame(dx,dy,n,p,ripple,side)) return;
    vec3 world = normalize(n-ripple);
    vec3 local = vec3(dot(world,right),dot(world,n),dot(world,back));
    water = vec4(0.70710678*(local.x+local.y),0.70710678*(local.y-local.x),local.z,length(ripple));
}
"""


def draw(runner,trees,animate=False):
    clocks = tuple(49.+i/16 for i in range(33)) if animate else TIMES
    strength = .6 if animate else 1.
    require((wall.N,wall.F)==(320,256),'Update the window fixture projection')
    source, uniforms = wall.fixture(0.)
    base = next(v for k,v,_ in source if k=='colortex7')
    optional = [k for k,_,_ in source+uniforms if k not in ('colortex5','colortex6','colortex7','depthtex1')]
    frames, stats = {}, {}
    reference = None
    band = [(x,y) for y in range(-58,-38) for x in range(-76,76)]
    for label,tree in trees.items():
        digest = bind(tree)
        code = ('#version 330 compatibility\n'+glsl.expand(tree/'lib/water_filtered_waves.glsl')+
                '\n'+glsl.expand(tree/'lib/water_flow.glsl')+FIELD)
        probe = runner.pair('composite1',dict(WATER_WAVE_STRENGTH=strength,WATER_WAVE_SPEED=1),wrapper=code)
        resolve = runner.pair('composite1',wall.OPTIONS)
        final = runner.pair('final',wall.OPTIONS)
        frames[label] = []
        samples = []
        for clock in (None,*clocks):
            inputs = source
            if clock is not None:
                field = runner.render('Stream',probe,wall.N,wall.N,uniforms=[
                    ('frameTimeCounter','f1',(clock,)),('cameraPositionInt','i3',(0,0,0)),
                    ('cameraPositionFract','f3',(0.,0.,0.)),('gbufferModelViewInverse','m4',IDENTITY)])
                require(wall.bench.finite_image(field) and all(abs(sum(v*v for v in q[:3])-1.)<.001
                        for a,b in zip(field,base) for q,p in zip(a,b) if p[3]),'Invalid flow capture')
                normals = [[q[:3]+(p[3],) for q,p in zip(a,b)] for a,b in zip(field,base)]
                inputs = [(k,normals if k=='colortex7' else v,f) for k,v,f in source]
            hdr = runner.render('Stream reflection',resolve,wall.N,wall.N,inputs,uniforms,optional=optional)
            frame = runner.render('Display',final,wall.N,wall.N,[('colortex0',hdr,'RGBA32F')])
            require(wall.bench.finite_image(hdr) and wall.bench.finite_image(frame),'Invalid reflection')
            signature = hashlib.sha256(runner.last_output.read_bytes()).hexdigest()
            if clock is None:
                reference = reference or signature
                require(reference==signature,'Level reflection changed')
                flat = frame
                continue
            slope_rms = math.sqrt(sum(wall.sample(field,x,y)[3]**2 for x,y in band)/len(band))
            delta_rms = math.sqrt(sum((u-v)**2 for x,y in band
                                       for u,v in zip(wall.sample(frame,x,y)[:3],
                                                      wall.sample(flat,x,y)[:3]))/(3*len(band)))
            crop = [[wall.sample(frame,x,y) for x in range(-85,85)] for y in range(-65,11)]
            frames[label].append(wall.bench.display_rows(crop))
            samples.append(dict(seconds=clock,slope_rms=slope_rms,rgb_rms=delta_rms,
                                display_sha256=signature))
            print(label,clock,slope_rms,delta_rms,flush=True)
        stats[label] = dict(shader_sha256=digest,samples=samples)
        require(bind(tree)==digest,'Source changed')
    a,b = stats['before']['samples'],stats['after']['samples']
    mid = clocks.index(50.)
    require(a[mid]['slope_rms']<1e-5 and min(s['slope_rms'] for s in b)>.01,'Missing flow contrast')
    require(a[mid]['rgb_rms']<.005 and min(s['rgb_rms'] for s in b)>.025,'Missing visible difference')
    return frames,dict(ok=True,scope=__doc__,graphics=runner.gl,shader_sha256=stats['after']['shader_sha256'],
                       options=wall.OPTIONS,clock=clocks,flow_strength=strength,flow_speed=1,slope_xz=[-2,-1],grade=math.sqrt(2.)/8,
                       band='x [-76,76), y [-58,-38) in the unrolled window grid',
                       flat_sha256=reference,viewport=[wall.N]*2,**stats)


def plate(frames,report,path):
    w,h = 1240,650
    bg,ink,muted = (9,25,38),(241,248,252),(163,191,207)
    mint,warm = (99,236,206),(255,190,134)
    labels = []
    def text(x,y,size,value,color=ink):
        labels.append((x,y,size,600,color,value,'Segoe UI'))
    def zh(x,y,size,value,color=muted):
        labels.append((x,y,size,400,color,value,'Microsoft YaHei UI'))
    text(28,14,16,'A U R O R A    /    W A T E R    L A B',mint)
    text(26,40,33,'When the current goes still')
    zh(28,89,18,'对比中间一列，旧版水纹相消时，窗灯倒影突然变得笔直。')
    text(813,29,18,'STREAM    /    OPENGL    /    SSR',muted)
    zh(813,61,17,'合成坡面测试    ·    非游戏截图')
    xs,ys = (164,518,872),(165,372)
    for x,t in zip(xs,TIMES):
        text(x,122,22,f'{t:.1f} s')
    for i,key in enumerate(('before','after')):
        y,accent = ys[i],(warm,mint)[i]
        text(28,y+36,26,key.title(),accent)
        zh(29,y+79,18,('旧版','新版')[i],ink)
        for x,s in zip(xs,report[key]['samples']):
            text(x,y+157,17,f"Ripple RMS   {s['slope_rms']:.4f}",accent)
            zh(x+188,y+158,16,'水纹强度')
    text(28,575,17,'The same slope and camera at three times. Only the current bends the reflected lights.',muted)
    zh(28,607,16,'固定镜头和坡向，单独观察顺流水纹对倒影的影响。数值为倒影区的水纹斜率均方根。')
    board = wall.typeset(w,h,labels,bg)
    require(all(r[-36:]==bytes(bg)*12 for r in board),'Label exceeds safe area')
    for y,sequence in zip(ys,frames.values()):
        for x,frame in zip(xs,sequence):
            for j,row in enumerate(frame):
                line = b''.join(bytes(p)*2 for p in row)
                for dy in (0,1):
                    board[y+2*j+dy][x*3:x*3+len(line)] = line
    wall.bench.png(path,[list(zip(row[::3],row[1::3],row[2::3])) for row in board])


def replay(frames,report,path):
    """Side-by-side APNG from native display pixels, held at the end for a restart."""
    import struct
    import zlib

    width,height = 1080,398
    bg,ink,muted = (9,25,38),(241,248,252),(163,191,207)
    mint,warm = (99,236,206),(255,190,134)
    labels = []
    def text(x,y,size,val,color=ink):
        labels.append((x,y,size,600,color,val,'Segoe UI'))
    def zh(x,y,size,val,color=muted):
        labels.append((x,y,size,400,color,val,'Microsoft YaHei UI'))

    text(20,11,20,'AURORA    /    CURRENT TEST',mint)
    zh(342,11,18,'斜流水纹    ·    慢放')
    text(746,13,16,'OPENGL    /    SYNTHETIC    /    0.5x',muted)
    text(20,51,22,'Before',warm)
    zh(106,54,18,'旧版')
    text(550,51,22,'After',mint)
    zh(619,54,18,'新版')
    zh(743,54,17,'观察中点时窗灯倒影的变化')
    for x,t in ((20,'49 s'),(520,'50 s'),(1020,'51 s')):
        text(x,354,18,t)
    board = wall.typeset(width,height,labels,bg)
    require(all(r[-36:]==bytes(bg)*12 for r in board),'Replay label exceeds safe area')
    count = len(report['clock'])
    require(count==33 and all(len(group)==count for group in frames.values()),'Missing replay samples')
    report.update(playback='Half-speed, 8 displayed frames/s, 16 samples/s. Last frame held for one second.',
                  replay_size=[width,height])
    def chunk(tag,payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload))
    data = bytearray(b'\x89PNG\r\n\x1a\n')
    data.extend(chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0)))
    data.extend(chunk(b'acTL',struct.pack('>II',count,0)))
    seq = 0
    for i in range(count):
        for x,group in zip((20,550),frames.values()):
            for j,row in enumerate(group[i]):
                line = b''.join(bytes(p)*3 for p in row)
                for dy in range(3):
                    board[90+3*j+dy][3*x:3*x+len(line)] = line
        pos = 20+round(1040*i/(count-1))
        for row in board[338:342]:
            row[60:3180] = bytes(mint)*(pos-20)+bytes((42,74,93))*(1060-pos)
        for row in board[332:348]:
            for x in (20,540,1060):
                row[3*(x-1):3*(x+1)] = bytes(ink)*2
        raw = b''.join(b'\0'+line for line in board)
        require(len(raw)==height*(1+3*width),'Bad replay frame')
        duration = 8 if i==count-1 else 1
        data.extend(chunk(b'fcTL',struct.pack('>IIIIIHHBB',seq,width,height,0,0,duration,8,0,0)))
        seq += 1
        payload = zlib.compress(raw,6)
        if i==0:
            data.extend(chunk(b'IDAT',payload))
        else:
            data.extend(chunk(b'fdAT',struct.pack('>I',seq)+payload))
            seq += 1
    data.extend(chunk(b'IEND',b''))
    with path.open('xb') as stream:
        stream.write(data)


def main(sequence=Sequence):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--replay',action='store_true',help='Write 33 native frames at default wave strength as APNG')
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--shaders',type=Path,default=gpu.SHADERS)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--plate',type=Path,required=True)
    p.add_argument('--cxx',default=shutil.which('g++'))
    args = p.parse_args()
    trees = dict(before=args.baseline.resolve(),after=args.shaders.resolve())
    out,image = args.report.resolve(),args.plate.resolve()
    require(args.cxx and image!=out and all(not p.exists() and all(t not in p.parents
            for t in trees.values()) for p in (out,image)),'Supply a compiler and new output paths')
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='stream-') as tmp:
        with sequence(Path(tmp),args.cxx) as runner:
            frames,data = draw(runner,trees,args.replay)
    (replay if args.replay else plate)(frames,data,image)
    data['plate_sha256'] = hashlib.sha256(image.read_bytes()).hexdigest()
    with out.open('x',encoding='utf8',newline='\n') as f:
        f.write(json.dumps(data,indent=2,allow_nan=False)+'\n')


if __name__=='__main__':
    main()
